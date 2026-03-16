"""
LLMFighter - LLM Client Abstraction Layer

Provides a unified interface for different LLM providers.
Handles prompt engineering, response parsing, and retry logic.
"""

import os
import json
import time
import random
import re
from abc import ABC, abstractmethod
from typing import Optional, Tuple, List
from datetime import datetime

from openai import AsyncOpenAI
from anthropic import AsyncAnthropic

from .models import (
    HiddenBoardView, Shot, ChatMessage, LLMMoveResponse, ShotResult
)


class LLMPlayer(ABC):
    """
    Abstract base class for LLM players.
    
    Each implementation handles a specific LLM provider.
    """

    def __init__(self, model: str, player_name: str):
        self.model = model
        self.player_name = player_name
        self.last_response_time_ms: int = 0

    @abstractmethod
    async def make_move(
        self,
        hidden_view: HiddenBoardView,
        shot_history: List[Shot],
        chat_history: List[ChatMessage],
        max_retries: int = 3
    ) -> Tuple[int, int, str, int]:
        """
        Get a move from the LLM.
        
        Args:
            hidden_view: The player's view of the game (NEVER includes opponent ships)
            shot_history: History of this player's shots
            chat_history: Chat messages from the game
            max_retries: Maximum retry attempts for invalid moves
            
        Returns:
            Tuple of (row, col, chat_message, response_time_ms)
        """
        pass

    def _build_prompt(
        self,
        hidden_view: HiddenBoardView,
        shot_history: List[Shot],
        chat_history: List[ChatMessage]
    ) -> str:
        """Build the prompt for the LLM."""
        
        # Recent shot history (last 5)
        recent_shots = shot_history[-5:] if shot_history else []
        shot_summary = ""
        if recent_shots:
            shot_lines = []
            for shot in recent_shots:
                col_letter = chr(ord('A') + shot.col)
                result_str = shot.result.value.upper()
                if shot.ship_name and shot.result != ShotResult.MISS:
                    shot_lines.append(f"  {col_letter}{shot.row}: {result_str} ({shot.ship_name})")
                else:
                    shot_lines.append(f"  {col_letter}{shot.row}: {result_str}")
            shot_summary = "Your recent shots:\n" + "\n".join(shot_lines)
        
        # Recent chat (last 3 from opponent)
        opponent_chats = [c for c in chat_history[-6:] if c.player != self.player_name][-3:]
        chat_summary = ""
        if opponent_chats:
            chat_lines = [f"  {c.player_name}: \"{c.message}\"" for c in opponent_chats]
            chat_summary = "Opponent's recent messages:\n" + "\n".join(chat_lines)

        prompt = f"""You are a naval commander playing Battleship. Make your next move.

YOUR BOARD (where opponent shoots at you):
{hidden_view.own_board_ascii}
Legend: S=your ship, H=opponent hit your ship, M=opponent missed, .=water

OPPONENT'S BOARD (where you shoot):
{hidden_view.opponent_board_ascii}
Legend: H=your hit, M=your miss, .=not yet targeted

Your ships remaining: {', '.join(hidden_view.own_ships_remaining) or 'NONE'}
Opponent ships remaining: {hidden_view.opponent_ships_remaining_count}

Your stats: {hidden_view.shots_fired} shots fired, {hidden_view.hits} hits ({hidden_view.accuracy}% accuracy)

{shot_summary}

{chat_summary}

INSTRUCTIONS:
1. Choose a cell to target on the opponent's board (where you see . = not yet targeted)
2. Provide a brief tactical message (1-2 sentences, stay in character as a naval commander)
3. Look for patterns - if you hit a ship, try adjacent cells to sink it

Respond with ONLY a valid JSON object in this exact format:
{{"row": <0-9>, "col": <0-9>, "message": "<your tactical message>"}}

Example: {{"row": 4, "col": 7, "message": "Targeting sector H4. All batteries, fire!"}}
"""
        return prompt

    def _parse_response(self, response_text: str) -> Optional[LLMMoveResponse]:
        """Parse LLM response into a move."""
        try:
            # Try to extract JSON from the response
            # Handle cases where LLM wraps JSON in markdown code blocks
            json_match = re.search(r'\{[^{}]*\}', response_text, re.DOTALL)
            if not json_match:
                return None
            
            json_str = json_match.group()
            data = json.loads(json_str)
            
            row = int(data.get('row', -1))
            col = int(data.get('col', -1))
            message = str(data.get('message', ''))
            
            if 0 <= row <= 9 and 0 <= col <= 9:
                return LLMMoveResponse(row=row, col=col, message=message)
            
            return None
        except (json.JSONDecodeError, ValueError, TypeError):
            return None

    def _get_random_valid_move(self, hidden_view: HiddenBoardView) -> Tuple[int, int]:
        """Fallback: pick a random cell that hasn't been shot."""
        # Parse the opponent board to find unshot cells
        lines = hidden_view.opponent_board_ascii.split('\n')[1:]  # Skip header
        valid_cells = []
        
        for row, line in enumerate(lines):
            parts = line.split()[1:]  # Skip row number
            for col, cell in enumerate(parts):
                if cell == '.':  # Not yet shot
                    valid_cells.append((row, col))
        
        if valid_cells:
            return random.choice(valid_cells)
        
        # Absolute fallback (shouldn't happen)
        return (random.randint(0, 9), random.randint(0, 9))


class OpenAIPlayer(LLMPlayer):
    """LLM player using OpenAI models (GPT-4, GPT-4o, etc.)."""

    def __init__(self, model: str, player_name: str):
        super().__init__(model, player_name)
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("OPENAI_API_KEY environment variable not set")
        self.client = AsyncOpenAI(api_key=api_key)
        
        # Extract just the model name if prefixed with "openai/"
        self.model_name = model.replace("openai/", "")

    async def make_move(
        self,
        hidden_view: HiddenBoardView,
        shot_history: List[Shot],
        chat_history: List[ChatMessage],
        max_retries: int = 3
    ) -> Tuple[int, int, str, int]:
        """Get a move from OpenAI."""
        
        prompt = self._build_prompt(hidden_view, shot_history, chat_history)
        
        for attempt in range(max_retries):
            start_time = time.time()
            
            try:
                response = await self.client.chat.completions.create(
                    model=self.model_name,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a naval commander in a Battleship game. Respond only with valid JSON."
                        },
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.7,
                    max_tokens=150
                )
                
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                
                response_text = response.choices[0].message.content or ""
                parsed = self._parse_response(response_text)
                
                if parsed:
                    return (parsed.row, parsed.col, parsed.message, response_time_ms)
                
                # Invalid response, add feedback for retry
                if attempt < max_retries - 1:
                    prompt += f"\n\nYour previous response was invalid. Please respond with ONLY valid JSON: {{\"row\": 0-9, \"col\": 0-9, \"message\": \"...\"}}"
                    
            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                print(f"OpenAI API error (attempt {attempt + 1}): {e}")
                
                if attempt == max_retries - 1:
                    break
        
        # Fallback to random move
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, "Systems malfunction. Firing blind!", self.last_response_time_ms)


class AnthropicPlayer(LLMPlayer):
    """LLM player using Anthropic models (Claude)."""

    def __init__(self, model: str, player_name: str):
        super().__init__(model, player_name)
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")
        self.client = AsyncAnthropic(api_key=api_key)
        
        # Extract just the model name if prefixed with "anthropic/"
        self.model_name = model.replace("anthropic/", "")

    async def make_move(
        self,
        hidden_view: HiddenBoardView,
        shot_history: List[Shot],
        chat_history: List[ChatMessage],
        max_retries: int = 3
    ) -> Tuple[int, int, str, int]:
        """Get a move from Anthropic Claude."""
        
        prompt = self._build_prompt(hidden_view, shot_history, chat_history)
        
        for attempt in range(max_retries):
            start_time = time.time()
            
            try:
                response = await self.client.messages.create(
                    model=self.model_name,
                    max_tokens=150,
                    system="You are a naval commander in a Battleship game. Respond only with valid JSON.",
                    messages=[
                        {"role": "user", "content": prompt}
                    ]
                )
                
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                
                response_text = response.content[0].text if response.content else ""
                parsed = self._parse_response(response_text)
                
                if parsed:
                    return (parsed.row, parsed.col, parsed.message, response_time_ms)
                
                # Invalid response, add feedback for retry
                if attempt < max_retries - 1:
                    prompt += f"\n\nYour previous response was invalid. Please respond with ONLY valid JSON: {{\"row\": 0-9, \"col\": 0-9, \"message\": \"...\"}}"
                    
            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                print(f"Anthropic API error (attempt {attempt + 1}): {e}")
                
                if attempt == max_retries - 1:
                    break
        
        # Fallback to random move
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, "Tactical systems offline. Emergency fire!", self.last_response_time_ms)


def create_llm_player(model: str, player_name: str) -> LLMPlayer:
    """
    Factory function to create the appropriate LLM player.
    
    Model format: "provider/model-name"
    Examples:
        - "openai/gpt-4o"
        - "openai/gpt-4-turbo"
        - "anthropic/claude-3-5-sonnet-20241022"
        - "anthropic/claude-3-opus-20240229"
    """
    model_lower = model.lower()
    
    if model_lower.startswith("openai/"):
        return OpenAIPlayer(model, player_name)
    elif model_lower.startswith("anthropic/"):
        return AnthropicPlayer(model, player_name)
    else:
        # Default to OpenAI if no provider prefix
        return OpenAIPlayer(f"openai/{model}", player_name)
