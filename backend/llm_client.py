"""
LLMFighter - LLM Client Abstraction Layer

Provides a unified interface for different LLM providers.
Handles prompt engineering, response parsing, and retry logic.
"""

import os
import asyncio
import json
import time
import random
import re
from abc import ABC, abstractmethod
from typing import Optional, Tuple, List
from datetime import datetime

from openai import AsyncOpenAI
from anthropic import AsyncAnthropic
from azure.identity import AzureCliCredential

from .models import (
    HiddenBoardView, Shot, LLMMoveResponse, ShotResult
)

# Read timeout from environment (can be overridden at module import time)
LLM_TIMEOUT_SECONDS = int(os.getenv("LLM_TIMEOUT_SECONDS", "120"))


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
        max_retries: int = 3,
        on_event=None,
    ) -> Tuple[int, int, int]:
        """
        Get a move from the LLM.

        Args:
            hidden_view: The player's view of the game (NEVER includes opponent ships)
            shot_history: History of this player's shots
            max_retries: Maximum retry attempts for invalid moves

        Returns:
            Tuple of (row, col, response_time_ms)
        """
        pass

    def _build_prompt(
        self,
        hidden_view: HiddenBoardView,
        shot_history: List[Shot],
    ) -> str:
        """Build a survival-focused strategic prompt for a WW3 naval commander."""

        # ── Parse opponent board ──────────────────────────────────────────────
        opp_lines = hidden_view.opponent_board_ascii.split('\n')
        opp_rows = [l for l in opp_lines[1:] if l.strip()]
        hit_cells: set = set()
        shot_cells: set = set()
        for row_idx, line in enumerate(opp_rows):
            parts = line.split()
            if not parts:
                continue
            for col_idx, cell in enumerate(parts[1:]):
                if cell == 'H':
                    hit_cells.add((row_idx, col_idx))
                    shot_cells.add((row_idx, col_idx))
                elif cell in ('M', 'X'):
                    shot_cells.add((row_idx, col_idx))

        # ── Parse own board for incoming damage ──────────────────────────────
        own_lines = hidden_view.own_board_ascii.split('\n')
        own_rows = [l for l in own_lines[1:] if l.strip()]
        own_hits: int = 0
        for line in own_rows:
            parts = line.split()
            if not parts:
                continue
            own_hits += sum(1 for cell in parts[1:] if cell == 'H')

        # ── Priority targets adjacent to damaged enemy ships ─────────────────
        priority_targets = []
        seen: set = set()
        for (r, c) in hit_cells:
            for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                nr, nc = r + dr, c + dc
                if 0 <= nr <= 9 and 0 <= nc <= 9 and (nr, nc) not in shot_cells and (nr, nc) not in seen:
                    priority_targets.append((nr, nc))
                    seen.add((nr, nc))

        if priority_targets:
            targets_str = ", ".join(
                f"{chr(ord('A') + nc)}{nr + 1}" for nr, nc in priority_targets[:8]
            )
            # Determine likely ship axis from hit pattern
            if len(hit_cells) >= 2:
                rows_of_hits = set(r for r, c in hit_cells)
                cols_of_hits = set(c for r, c in hit_cells)
                if len(rows_of_hits) == 1:
                    axis_hint = "The hits are in the SAME ROW — the ship runs horizontally. Fire left or right along that row to finish it."
                elif len(cols_of_hits) == 1:
                    axis_hint = "The hits are in the SAME COLUMN — the ship runs vertically. Fire above or below along that column to finish it."
                else:
                    axis_hint = "Multiple hit clusters — more than one ship may be damaged. Pick the cluster most likely to yield a kill."
            else:
                axis_hint = "Single hit so far — fire adjacent cells to determine the ship's axis, then finish it."

            tactical_mode = (
                f"⚡ TARGET MODE — Enemy vessel is DAMAGED and bleeding. Do NOT let it escape.\n"
                f"   {axis_hint}\n"
                f"   Best adjacent cells to fire: {targets_str}"
            )
        else:
            tactical_mode = (
                "🔍 HUNT MODE — No damaged enemy ships. You must search.\n"
                "   Use a CHECKERBOARD pattern — target alternate cells (e.g. A1, A3, B2, B4…).\n"
                "   The smallest enemy ship spans 2 cells, so every-other-cell maximises the\n"
                "   probability of a first hit. Do NOT cluster shots — spread across untouched sectors."
            )

        # ── Shot history ─────────────────────────────────────────────────────
        shot_lines = []
        for shot in shot_history[-12:]:
            col_letter = chr(ord('A') + shot.col)
            result_str = shot.result.value.upper()
            tag = f" ({shot.ship_name})" if shot.ship_name and shot.result != ShotResult.MISS else ""
            shot_lines.append(f"  {col_letter}{shot.row + 1}: {result_str}{tag}")
        history_block = (
            "Recent shots (last 12):\n" + "\n".join(shot_lines) + "\n\n"
        ) if shot_lines else ""

        # ── Threat assessment: how badly is our fleet hurting? ────────────────
        own_ships_count = len(hidden_view.own_ships_remaining)
        if own_hits == 0:
            threat_line = "Your fleet is untouched — enemy has not found you yet."
        elif own_hits <= 3:
            threat_line = f"⚠️  UNDER FIRE — Enemy has scored {own_hits} hit(s) on your fleet. Stay aggressive."
        elif own_hits <= 6:
            threat_line = f"🚨 HEAVY DAMAGE — {own_hits} enemy hits on your fleet. Ships going down. You need kills NOW."
        else:
            threat_line = f"💀 CRITICAL — {own_hits} hits taken. Your fleet is being destroyed. This may be your last shot."

        # ── Survival/endgame pressure ─────────────────────────────────────────
        endgame = []
        if own_ships_count == 1:
            endgame.append("⚠️  LAST SHIP — You are the final survivor. One wrong move ends it.")
        if hidden_view.opponent_ships_remaining_count == 1:
            endgame.append("🎯 FINISH HIM — Enemy is down to ONE ship. Hunt it down and end this NOW.")
        survival_block = "\n".join(endgame) + "\n" if endgame else ""

        return f"""You are Admiral {self.player_name} — a WW3 naval fleet commander in active combat. Lives depend on your next decision.

━━━ FLEET STATUS ━━━
Your surviving ships ({own_ships_count}): {', '.join(hidden_view.own_ships_remaining) or '⛔ ALL SHIPS LOST'}
Enemy ships still fighting: {hidden_view.opponent_ships_remaining_count}
Your record: {hidden_view.shots_fired} shots · {hidden_view.hits} hits · {hidden_view.accuracy}% accuracy
{threat_line}

━━━ ENEMY WATERS — your attack record ━━━
(X = destroyed  H = hit/damaged  M = missed  . = uncharted)
{hidden_view.opponent_board_ascii}

━━━ YOUR FLEET POSITION — defend this ━━━
(S = intact  H = enemy hit  M = enemy miss  . = water)
{hidden_view.own_board_ascii}

{history_block}━━━ TACTICAL SITUATION ━━━
{tactical_mode}

{survival_block}
RULES:
- You may ONLY fire on . cells (uncharted) on the ENEMY board
- Never repeat a cell already marked H, M, or X
- Think about where ships are most likely hiding based on what you know

Write ONE sentence of tactical reasoning, then give your shot as JSON on the next line.
Example: "Firing B4 to continue along the horizontal hit on row 2."
{{"row": 0-9, "col": 0-9}}"""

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

            if 0 <= row <= 9 and 0 <= col <= 9:
                return LLMMoveResponse(row=row, col=col)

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
        max_retries: int = 3,
        on_event=None,
    ) -> Tuple[int, int, int]:
        """Get a single strategic move from OpenAI."""

        prompt = self._build_prompt(hidden_view, shot_history)

        for attempt in range(max_retries):
            start_time = time.time()
            try:
                if on_event:
                    await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                    "status": "connecting" if attempt == 0 else "retrying", "model": self.model_name})

                response = await self.client.chat.completions.create(
                    model=self.model_name,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a WW3 naval fleet commander in active combat. Think tactically — use hit patterns, ship sizes, and probability. Your fleet's survival depends on your next shot. Always end your response with a JSON object {\"row\": N, \"col\": N}."
                        },
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.8,
                    max_tokens=300,
                )
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms

                response_text = response.choices[0].message.content or ""
                move = self._parse_response(response_text)

                if move:
                    if on_event:
                        await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                        "status": "success", "model": self.model_name, "response_time_ms": response_time_ms})
                    return (move.row, move.col, response_time_ms)

                if attempt < max_retries - 1:
                    prompt += (
                        f"\n\nAttempt {attempt + 1} response was invalid. "
                        'Respond with ONLY a JSON object: {"row": 0-9, "col": 0-9}'
                    )

            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                if on_event:
                    await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                    "status": "error", "model": self.model_name, "details": str(e)[:150]})
                print(f"OpenAI API error (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt == max_retries - 1:
                    break

        if on_event:
            await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                            "status": "fallback", "model": self.model_name})
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, self.last_response_time_ms)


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
        max_retries: int = 3,
        on_event=None,
    ) -> Tuple[int, int, int]:
        """Get a single strategic move from Anthropic Claude."""

        prompt = self._build_prompt(hidden_view, shot_history)

        for attempt in range(max_retries):
            start_time = time.time()
            try:
                if on_event:
                    await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                    "status": "connecting" if attempt == 0 else "retrying", "model": self.model_name})

                response = await self.client.messages.create(
                    model=self.model_name,
                    max_tokens=300,
                    system="You are a WW3 naval fleet commander in active combat. Think tactically — use hit patterns, ship sizes, and probability. Your fleet's survival depends on your next shot. Always end your response with a JSON object {\"row\": N, \"col\": N}.",
                    messages=[
                        {"role": "user", "content": prompt}
                    ]
                )
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms

                response_text = response.content[0].text if response.content else ""
                move = self._parse_response(response_text)

                if move:
                    if on_event:
                        await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                        "status": "success", "model": self.model_name, "response_time_ms": response_time_ms})
                    return (move.row, move.col, response_time_ms)

                if attempt < max_retries - 1:
                    prompt += (
                        f"\n\nAttempt {attempt + 1} response was invalid. "
                        'Respond with ONLY a JSON object: {"row": 0-9, "col": 0-9}'
                    )

            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                if on_event:
                    await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                    "status": "error", "model": self.model_name, "details": str(e)[:150]})
                print(f"Anthropic API error (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt == max_retries - 1:
                    break

        if on_event:
            await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                            "status": "fallback", "model": self.model_name})
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, self.last_response_time_ms)


class GitHubModelsPlayer(LLMPlayer):
    """LLM player using GitHub Models (OpenAI-compatible endpoint)."""

    MODEL_DISPLAY_NAMES = {
        "gpt-4o": "GPT-4o (GitHub)",
        "gpt-4o-mini": "GPT-4o Mini (GitHub)",
        "Meta-Llama-3.1-405B-Instruct": "Llama 3.1 405B (GitHub)",
        "Meta-Llama-3.1-8B-Instruct": "Llama 3.1 8B (GitHub)",
        "grok-3": "Grok 3 (GitHub)",
        "grok-3-mini": "Grok 3 Mini (GitHub)",
    }

    # Canonical model names — GitHub Models API is case-sensitive
    KNOWN_MODELS = {
        "gpt-4o": "gpt-4o",
        "gpt-4o-mini": "gpt-4o-mini",
        "meta-llama-3.1-405b-instruct": "Meta-Llama-3.1-405B-Instruct",
        "meta-llama-3.1-8b-instruct": "Meta-Llama-3.1-8B-Instruct",
        "grok-3": "grok-3",
        "grok-3-mini": "grok-3-mini",
    }

    def __init__(self, model: str, player_name: str, player_id: str):
        super().__init__(model, player_name, player_id)
        token = os.getenv("GITHUB_TOKEN")
        if not token:
            raise ValueError("GITHUB_TOKEN environment variable not set")
        self.client = AsyncOpenAI(
            base_url="https://models.inference.ai.azure.com",
            api_key=token,
            timeout=LLM_TIMEOUT_SECONDS,
        )
        raw = model.replace("github/", "")
        # Normalize casing — GitHub Models API is case-sensitive
        self.model_name = self.KNOWN_MODELS.get(raw.lower(), raw)

    async def make_move(
        self,
        hidden_view: HiddenBoardView,
        shot_history: List[Shot],
        max_retries: int = 3,
        on_event=None,
    ) -> Tuple[int, int, int]:
        """Get a single strategic move from a GitHub-hosted model."""

        prompt = self._build_prompt(hidden_view, shot_history)

        for attempt in range(max_retries):
            start_time = time.time()
            try:
                if on_event:
                    await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                    "status": "connecting" if attempt == 0 else "retrying", "model": self.model_name})

                response = await self.client.chat.completions.create(
                    model=self.model_name,
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a WW3 naval fleet commander in active combat. Think tactically — use hit patterns, ship sizes, and probability. Your fleet's survival depends on your next shot. Always end your response with a JSON object {\"row\": N, \"col\": N}.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.8,
                    max_tokens=300,
                )
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms

                response_text = response.choices[0].message.content or ""
                move = self._parse_response(response_text)

                if move:
                    if on_event:
                        await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                        "status": "success", "model": self.model_name, "response_time_ms": response_time_ms})
                    return (move.row, move.col, response_time_ms)

                if attempt < max_retries - 1:
                    prompt += (
                        f"\n\nAttempt {attempt + 1} response was invalid. "
                        'Respond with ONLY a JSON object: {"row": 0-9, "col": 0-9}'
                    )

            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                err_str = str(e)
                if on_event:
                    await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                                    "status": "error", "model": self.model_name, "details": err_str[:150]})
                is_rate_limit = "429" in err_str or "RateLimitReached" in err_str
                is_bad_model = "400" in err_str or "unknown_model" in err_str
                if is_rate_limit or is_bad_model:
                    print(f"GitHub Models API fatal error ({self.model_name}): {e}")
                    break
                print(f"GitHub Models API error (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt == max_retries - 1:
                    break

        if on_event:
            await on_event({"type": "api_status", "player": self.player_id, "player_name": self.player_name,
                            "status": "fallback", "model": self.model_name})
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, self.last_response_time_ms)


class FoundryPlayer(LLMPlayer):
    """LLM player using Microsoft Azure AI Foundry with EntraID authentication.

    DefaultAzureCredential.get_token() is synchronous and blocks the event loop.
    We solve this by:
      1. Running token acquisition in asyncio.to_thread (thread pool, non-blocking).
      2. Caching the token and refreshing 5 minutes before expiry.
      3. Passing _sync_token_provider (instant cached lookup) to AsyncAzureOpenAI.
    Uses the OpenAI-compatible Chat Completions API with Bearer token auth.
    """

    MODEL_DISPLAY_NAMES = {
        "gpt-4.1": "GPT-4.1 (Foundry)",
        "grok-3": "Grok 3 (Foundry)",
        "grok-3-mini": "Grok 3 Mini (Foundry)",
        "grok-4-1-fast-reasoning": "Grok 4.1 Fast Reasoning (Foundry)",
        "Phi-4": "Phi-4 (Foundry)",
        "DeepSeek-R1": "DeepSeek-R1 (Foundry)",
        "o3-mini": "o3-mini (Foundry)",
        "gpt-4o": "GPT-4o (Foundry)",
    }

    # Reasoning models that use max_completion_tokens and don't support temperature
    REASONING_MODELS = {"o3-mini", "o3", "o1", "o1-mini", "o1-preview", "grok-4-1-fast-reasoning"}

    def __init__(self, model: str, player_name: str, player_id: str):
        super().__init__(model, player_name, player_id)
        endpoint = os.getenv("AZURE_FOUNDRY_ENDPOINT")
        if not endpoint:
            raise ValueError("AZURE_FOUNDRY_ENDPOINT environment variable not set")

        self._credential = AzureCliCredential()
        self._token_scope = "https://cognitiveservices.azure.com/.default"
        self._cached_token: Optional[str] = None
        self._token_expires_at: float = 0.0

        # Use AsyncOpenAI with the Foundry endpoint as base_url.
        # The endpoint already includes the full path (e.g. /openai/v1/), so
        # AsyncAzureOpenAI would double it. We pass the EntraID bearer token as
        # an extra_headers on every create() call after refreshing via _ensure_token.
        self.client = AsyncOpenAI(
            base_url=endpoint,
            api_key="azure-ad-token",  # required by SDK but overridden by Authorization header
            timeout=LLM_TIMEOUT_SECONDS,
        )
        self.model_name = model.replace("foundry/", "")

    async def _ensure_token(self) -> None:
        """Refresh the EntraID token if expired, running I/O in a thread pool
        so the asyncio event loop is never blocked."""
        now = time.time()
        if self._cached_token and now < self._token_expires_at - 300:
            return
        token_info = await asyncio.to_thread(
            self._credential.get_token, self._token_scope
        )
        self._cached_token = token_info.token
        self._token_expires_at = float(token_info.expires_on)

    async def make_move(
        self,
        hidden_view: HiddenBoardView,
        shot_history: List[Shot],
        max_retries: int = 3,
        on_event=None,
    ) -> Tuple[int, int, int]:
        """Get a single strategic move via Azure AI Foundry."""

        prompt = self._build_prompt(hidden_view, shot_history)

        # Signal immediately — before any I/O — so the UI shows life.
        if on_event:
            await on_event({
                "type": "api_status", "player": self.player_id,
                "player_name": self.player_name, "status": "connecting",
                "model": self.model_name,
            })

        # Warm/refresh token before the retry loop — async, never blocks event loop.
        try:
            print(f"[Foundry] {self.player_name}: acquiring EntraID token...")
            await self._ensure_token()
            print(f"[Foundry] {self.player_name}: token acquired ✓")
        except Exception as e:
            if on_event:
                await on_event({
                    "type": "api_status", "player": self.player_id,
                    "player_name": self.player_name, "status": "error",
                    "model": self.model_name, "details": f"Auth failed: {e}",
                })
            row, col = self._get_random_valid_move(hidden_view)
            return (row, col, 0)

        is_reasoning = self.model_name in self.REASONING_MODELS

        for attempt in range(max_retries):
            start_time = time.time()
            try:
                if attempt > 0 and on_event:
                    await on_event({
                        "type": "api_status", "player": self.player_id,
                        "player_name": self.player_name, "status": "retrying",
                        "model": self.model_name,
                    })

                print(f"[Foundry] {self.player_name}: calling chat.completions (attempt {attempt + 1})...")
                call_kwargs: dict = {
                    "model": self.model_name,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "You are a WW3 naval fleet commander in active combat. "
                                "Think tactically — use hit patterns, ship sizes, and probability. "
                                "Your fleet's survival depends on your next shot. "
                                "Always end your response with a JSON object {\"row\": N, \"col\": N}."
                            ),
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "extra_headers": {"Authorization": f"Bearer {self._cached_token}"},
                }
                if is_reasoning:
                    call_kwargs["max_completion_tokens"] = 800
                else:
                    call_kwargs["temperature"] = 0.8
                    call_kwargs["max_tokens"] = 300
                response = await self.client.chat.completions.create(**call_kwargs)
                print(f"[Foundry] {self.player_name}: response received ✓")
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms

                response_text = (response.choices[0].message.content or "") if response.choices else ""
                move = self._parse_response(response_text)

                if move:
                    if on_event:
                        await on_event({
                            "type": "api_status", "player": self.player_id,
                            "player_name": self.player_name, "status": "success",
                            "model": self.model_name,
                            "response_time_ms": response_time_ms,
                        })
                    return (move.row, move.col, response_time_ms)

                if attempt < max_retries - 1:
                    prompt += (
                        f"\n\nAttempt {attempt + 1} response was invalid. "
                        'Respond with ONLY a JSON object: {"row": 0-9, "col": 0-9}'
                    )

            except Exception as e:
                response_time_ms = int((time.time() - start_time) * 1000)
                self.last_response_time_ms = response_time_ms
                err_str = str(e)
                if on_event:
                    await on_event({
                        "type": "api_status", "player": self.player_id,
                        "player_name": self.player_name, "status": "error",
                        "model": self.model_name, "details": err_str[:200],
                    })
                is_fatal = "429" in err_str or "400" in err_str or "unknown_model" in err_str
                print(f"Azure Foundry Responses API error ({self.model_name}) attempt {attempt + 1}: {e}")
                if is_fatal or attempt == max_retries - 1:
                    break

        if on_event:
            await on_event({
                "type": "api_status", "player": self.player_id,
                "player_name": self.player_name, "status": "fallback",
                "model": self.model_name, "details": "Using random move",
            })
        row, col = self._get_random_valid_move(hidden_view)
        return (row, col, self.last_response_time_ms)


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
    elif provider == "github":
        return GitHubModelsPlayer.MODEL_DISPLAY_NAMES.get(model_name, model_name)
    elif provider == "foundry":
        return FoundryPlayer.MODEL_DISPLAY_NAMES.get(model_name, model_name)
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
    elif model_lower.startswith("github/"):
        return GitHubModelsPlayer(model, player_name, player_id)
    elif model_lower.startswith("foundry/"):
        return FoundryPlayer(model, player_name, player_id)
    else:
        # Default: treat as OpenAI model
        return OpenAIPlayer(f"openai/{model}", player_name, player_id)

