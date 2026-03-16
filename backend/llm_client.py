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

# Read timeout from environment (can be overridden at module import time)
LLM_TIMEOUT_SECONDS = int(os.getenv("LLM_TIMEOUT_SECONDS", "30"))


class LLMPlayer(ABC):
    """
    Abstract base class for LLM players.

    Each implementation handles a specific LLM provider.
    """

    def __init__(self, model: str, player_name: str, player_id: str):
        self.model = model
        self.player_name = player_name
        self.player_id = player_id  # "player1" or "player2"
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

        # Recent chat from opponent only (filter by player_id, not player_name)
        opponent_chats = [c for c in chat_history[-6:] if c.player != self.player_id][-3:]
        chat_summary = ""
        if opponent_chats:
            chat_lines = [f"  {c.player_name}: \"{c.message}\"" for c in opponent_chats]
            chat_summary = "Opponent's recent messages:\n" + "\n".join(chat_lines)

        prompt = f"""You are a naval commander playing Battleship. Make your next move.

YOUR BOARD (where opponent shoots at you):
{hidden_view.own_board_ascii}
Legend: S=your ship  H=opponent hit your ship  M=opponent missed  .=water

OPPONENT'S BOARD (where you shoot):
{hidden_view.opponent_board_ascii}
Legend: X=sunk ship cell  H=your hit (ship still afloat)  M=your miss  .=not yet targeted

Your ships still afloat: {', '.join(hidden_view.own_ships_remaining) or 'NONE — you have lost!'}
Opponent ships remaining: {hidden_view.opponent_ships_remaining_count}

Your stats: {hidden_view.shots_fired} shots fired, {hidden_view.hits} hits ({hidden_view.accuracy}% accuracy)

{shot_summary}

{chat_summary}

STRATEGY TIPS:
- Target cells marked . on the opponent board
- If you scored a hit (H), try adjacent cells to sink the ship
- Avoid cells already marked H, X, or M

Respond with ONLY a valid JSON object in this exact format:
{{"row": <integer 0-9>, "col": <integer 0-9>, "message": "<1-2 sentence tactical message in character>"}}

Example: {{"row": 4, "col": 7, "message": "Targeting sector H4. All batteries, fire!"}}
"""
        return prompt

    def _parse_response(self, response_text: str) -> Optional[LLMMoveResponse]:
        """Parse LLM response into a move."""
        try:
            # Handle markdown code blocks (```json ... ```)
            text = re.sub(r'```(?:json)?\s*', '', response_text).strip()
            # Extract the first JSON object
            json_match = re.search(r'\{[^{}]*\}', text, re.DOTALL)
            if not json_match:
                return None

            data = json.loads(json_match.group())
            row = int(data.get('row', -1))
            col = int(data.get('col', -1))
            message = str(data.get('message', '')).strip()

            if 0 <= row <= 9 and 0 <= col <= 9:
                return LLMMoveResponse(row=row, col=col, message=message)

            return None
        except (json.JSONDecodeError, ValueError, TypeError):
            return None

    def _get_random_valid_move(self, hidden_view: HiddenBoardView) -> Tuple[int, int]:
        """Fallback: pick a random cell that hasn't been shot yet."""
        lines = hidden_view.opponent_board_ascii.split('\n')[1:]  # Skip column header
        valid_cells = []

        for row_idx, line in enumerate(lines):
            parts = line.split()
            if not parts:
                continue
            cells = parts[1:]  # Skip the row number
            for col_idx, cell in enumerate(cells):
                if cell == '.':
                    valid_cells.append((row_idx, col_idx))

        if valid_cells:
            return random.choice(valid_cells)

        # Absolute fallback: every cell has been shot — pick any (game is nearly over)
        return (random.randint(0, 9), random.randint(0, 9))


class OpenAIPlayer(LLMPlayer):
    """LLM player using OpenAI models (GPT-4o, GPT-4-turbo, etc.)."""

    # Human-readable display names for known models
    MODEL_DISPLAY_NAMES = {
        "gpt-4o": "GPT-4o",
        "gpt-4-turbo": "GPT-4 Turbo",
        "gpt-4": "GPT-4",
        "gpt-3.5-turbo": "GPT-3.5 Turbo",
        "gpt-4o-mini": "GPT-4o Mini",
    }

    def __init__(self, model: str, player_name: str, player_id: str):
        super().__init__(model, player_name, player_id)
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("OPENAI_API_KEY environment variable not set")
        self.client = AsyncOpenAI(api_key=api_key, timeout=LLM_TIMEOUT_SECONDS)

        # Strip provider prefix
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
                            "content": "You are a naval commander in a Battleship game. Always respond with valid JSON only."
                        },
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.7,
                    max_tokens=200
                )
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms

                response_text = response.choices[0].message.content or ""
                parsed = self._parse_response(response_text)

                if parsed:
                    return (parsed.row, parsed.col, parsed.message, response_time_ms)

                # Retry with feedback
                if attempt < max_retries - 1:
                    prompt += (
                        f"\n\nAttempt {attempt + 1} response was invalid JSON or out-of-range coordinates."
                        " Respond with ONLY: {\"row\": 0-9, \"col\": 0-9, \"message\": \"...\"}"
                    )

            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                print(f"OpenAI API error (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt == max_retries - 1:
                    break

        # All retries exhausted — random fallback
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, "Systems malfunction. Firing blind!", self.last_response_time_ms)


class AnthropicPlayer(LLMPlayer):
    """LLM player using Anthropic models (Claude 3.5 Sonnet, Claude 3 Opus, etc.)."""

    # Human-readable display names for known models
    MODEL_DISPLAY_NAMES = {
        "claude-3-5-sonnet-20241022": "Claude 3.5 Sonnet",
        "claude-3-5-sonnet-20240620": "Claude 3.5 Sonnet",
        "claude-3-opus-20240229": "Claude 3 Opus",
        "claude-3-haiku-20240307": "Claude 3 Haiku",
        "claude-3-sonnet-20240229": "Claude 3 Sonnet",
    }

    def __init__(self, model: str, player_name: str, player_id: str):
        super().__init__(model, player_name, player_id)
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")
        self.client = AsyncAnthropic(api_key=api_key, timeout=LLM_TIMEOUT_SECONDS)

        # Strip provider prefix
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
                    max_tokens=200,
                    system="You are a naval commander in a Battleship game. Always respond with valid JSON only.",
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

                # Retry with feedback
                if attempt < max_retries - 1:
                    prompt += (
                        f"\n\nAttempt {attempt + 1} response was invalid JSON or out-of-range coordinates."
                        " Respond with ONLY: {\"row\": 0-9, \"col\": 0-9, \"message\": \"...\"}"
                    )

            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                print(f"Anthropic API error (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt == max_retries - 1:
                    break

        # All retries exhausted — random fallback
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, "Tactical systems offline. Emergency fire!", self.last_response_time_ms)


def get_display_name(model: str) -> str:
    """
    Return a human-readable display name for a model string.

    Examples:
        "openai/gpt-4o"                          → "GPT-4o"
        "anthropic/claude-3-5-sonnet-20241022"   → "Claude 3.5 Sonnet"
        "openai/unknown-model"                   → "unknown-model"
    """
    model_name = model.split("/", 1)[-1] if "/" in model else model
    provider = model.split("/", 1)[0].lower() if "/" in model else ""

    if provider == "openai":
        return OpenAIPlayer.MODEL_DISPLAY_NAMES.get(model_name, model_name.upper())
    elif provider == "anthropic":
        return AnthropicPlayer.MODEL_DISPLAY_NAMES.get(model_name, model_name.title())
    return model_name


def create_llm_player(model: str, player_name: str, player_id: str) -> LLMPlayer:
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
        return OpenAIPlayer(model, player_name, player_id)
    elif model_lower.startswith("anthropic/"):
        return AnthropicPlayer(model, player_name, player_id)
    else:
        # Default: treat as OpenAI model
        return OpenAIPlayer(f"openai/{model}", player_name, player_id)

