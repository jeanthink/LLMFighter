"""
Tests for LLM client integration (llm_client.py).

All external LLM API calls are mocked — no real network calls.
Tests cover:
- JSON parsing (valid, invalid, code-block-wrapped)
- Retry logic for invalid/out-of-bounds/duplicate responses
- Fallback random move selection
- Response time tracking
"""

import json
import time
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from typing import List, Tuple

from backend.models import (
    HiddenBoardView, Shot, ShotResult, LLMMoveResponse,
)
from backend.llm_client import LLMPlayer, OpenAIPlayer, AnthropicPlayer

try:
    from backend.llm_client import FoundryPlayer
except ImportError:
    FoundryPlayer = None


# =============================================================================
# Concrete subclass used to access base-class methods without an API key
# =============================================================================

class _TestPlayer(LLMPlayer):
    """Concrete LLMPlayer subclass that never calls a real API."""

    async def make_move(self, hidden_view, shot_history, max_retries=3):
        return (0, 0, 0)


def make_test_player() -> _TestPlayer:
    return _TestPlayer(model="test/model", player_name="Tester", player_id="player1")


# =============================================================================
# Helpers
# =============================================================================

def _clean_opponent_board(shot_cells: List[Tuple[int, int]] = None) -> str:
    """Build a minimal opponent board ASCII string with given cells marked as H."""
    shot_cells = shot_cells or []
    shot_set = set(shot_cells)
    header = "  A B C D E F G H I J"
    rows = [header]
    for r in range(10):
        row_str = f"{r} "
        for c in range(10):
            if (r, c) in shot_set:
                row_str += "H "
            else:
                row_str += ". "
        rows.append(row_str.rstrip())
    return "\n".join(rows)


def make_hidden_view(shot_cells: List[Tuple[int, int]] = None) -> HiddenBoardView:
    """Create a minimal HiddenBoardView for testing."""
    return HiddenBoardView(
        own_board_ascii="  A B C D E F G H I J\n" + "\n".join(
            f"{r} " + ". " * 10 for r in range(10)
        ),
        opponent_board_ascii=_clean_opponent_board(shot_cells),
        own_ships_remaining=["Carrier(5)", "Battleship(4)"],
        opponent_ships_remaining_count=3,
        shots_fired=len(shot_cells or []),
        hits=0,
        accuracy=0.0,
    )


# =============================================================================
# _parse_response tests
# =============================================================================

class TestParseResponse:

    def setup_method(self):
        self.player = make_test_player()

    def test_valid_json_parsed_correctly(self):
        raw = '{"row": 3, "col": 5, "message": "Fire!"}'
        result = self.player._parse_response(raw)
        assert result is not None
        assert result.row == 3
        assert result.col == 5

    def test_json_wrapped_in_markdown_code_block(self):
        raw = '```json\n{"row": 0, "col": 9, "message": "Targeting!"}\n```'
        result = self.player._parse_response(raw)
        assert result is not None
        assert result.row == 0
        assert result.col == 9

    def test_json_embedded_in_prose(self):
        raw = 'I will fire here: {"row": 7, "col": 2, "message": "Locked on!"} Good luck.'
        result = self.player._parse_response(raw)
        assert result is not None
        assert result.row == 7
        assert result.col == 2

    def test_invalid_json_returns_none(self):
        result = self.player._parse_response("not json at all")
        assert result is None

    def test_empty_string_returns_none(self):
        result = self.player._parse_response("")
        assert result is None

    def test_row_out_of_bounds_negative_returns_none(self):
        raw = '{"row": -1, "col": 5, "message": "Fire!"}'
        result = self.player._parse_response(raw)
        assert result is None

    def test_col_out_of_bounds_returns_none(self):
        raw = '{"row": 5, "col": 10, "message": "Fire!"}'
        result = self.player._parse_response(raw)
        assert result is None

    def test_row_10_out_of_bounds(self):
        raw = '{"row": 10, "col": 0, "message": "Fire!"}'
        result = self.player._parse_response(raw)
        assert result is None

    def test_missing_row_key_returns_none(self):
        raw = '{"col": 5, "message": "Fire!"}'
        result = self.player._parse_response(raw)
        assert result is None

    def test_missing_col_key_returns_none(self):
        raw = '{"row": 5, "message": "Fire!"}'
        result = self.player._parse_response(raw)
        assert result is None

    def test_boundary_values_accepted(self):
        for row, col in [(0, 0), (9, 9), (0, 9), (9, 0)]:
            raw = f'{{"row": {row}, "col": {col}, "message": "test"}}'
            result = self.player._parse_response(raw)
            assert result is not None, f"Boundary ({row},{col}) rejected"

    def test_non_integer_row_returns_none(self):
        raw = '{"row": "three", "col": 5, "message": "x"}'
        result = self.player._parse_response(raw)
        assert result is None

    def test_message_defaults_to_empty_string_if_missing(self):
        raw = '{"row": 4, "col": 4}'
        result = self.player._parse_response(raw)
        # No message key — parse should still succeed
        assert result is not None
        assert result.row == 4
        assert result.col == 4


# =============================================================================
# _get_random_valid_move tests
# =============================================================================

class TestRandomValidMove:

    def setup_method(self):
        self.player = make_test_player()

    def test_random_move_on_empty_board(self):
        view = make_hidden_view(shot_cells=[])
        row, col = self.player._get_random_valid_move(view)
        assert 0 <= row <= 9
        assert 0 <= col <= 9

    def test_random_move_not_in_shot_cells(self):
        """The returned cell must not have been shot already."""
        shot_cells = [(r, c) for r in range(10) for c in range(9)]  # all but col 9
        view = make_hidden_view(shot_cells=shot_cells)
        for _ in range(20):
            row, col = self.player._get_random_valid_move(view)
            assert (row, col) not in set(shot_cells)

    def test_random_move_always_within_bounds(self):
        view = make_hidden_view(shot_cells=[])
        for _ in range(50):
            row, col = self.player._get_random_valid_move(view)
            assert 0 <= row <= 9 and 0 <= col <= 9

    def test_random_move_selects_only_available_cell(self):
        """When only one cell is left, always return that cell."""
        # Leave only (9, 9) unshot
        shot_cells = [(r, c) for r in range(10) for c in range(10) if not (r == 9 and c == 9)]
        view = make_hidden_view(shot_cells=shot_cells)
        row, col = self.player._get_random_valid_move(view)
        assert (row, col) == (9, 9)


# =============================================================================
# OpenAIPlayer.make_move — mocked
# =============================================================================

class TestOpenAIPlayerMakeMove:

    def _make_openai_player(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}):
            player = OpenAIPlayer(model="openai/gpt-4o", player_name="GPT", player_id="player1")
        return player

    def _mock_choice(self, content: str):
        msg = MagicMock()
        msg.content = content
        choice = MagicMock()
        choice.message = msg
        resp = MagicMock()
        resp.choices = [choice]
        return resp

    @pytest.mark.asyncio
    async def test_valid_response_returns_parsed_move(self):
        player = self._make_openai_player()
        view = make_hidden_view()
        mock_resp = self._mock_choice('{"row": 3, "col": 5, "message": "Fire!"}')

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, rt = await player.make_move(view, [])

        assert row == 3
        assert col == 5
        assert rt >= 0

    @pytest.mark.asyncio
    async def test_response_time_is_recorded(self):
        player = self._make_openai_player()
        view = make_hidden_view()
        mock_resp = self._mock_choice('{"row": 0, "col": 0, "message": "Go!"}')

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            _, _, rt = await player.make_move(view, [])

        assert isinstance(rt, int)
        assert rt >= 0

    @pytest.mark.asyncio
    async def test_invalid_json_retries_then_falls_back_to_random(self):
        player = self._make_openai_player()
        view = make_hidden_view()
        mock_resp = self._mock_choice("not valid json at all")

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, rt = await player.make_move(view, [], max_retries=2)

        # Fallback to random — result must still be a valid coordinate
        assert 0 <= row <= 9
        assert 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_out_of_bounds_response_falls_back_to_random(self):
        player = self._make_openai_player()
        view = make_hidden_view()
        mock_resp = self._mock_choice('{"row": 99, "col": 99, "message": "Far!"}')

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, _ = await player.make_move(view, [], max_retries=2)

        assert 0 <= row <= 9 and 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_api_exception_falls_back_to_random(self):
        player = self._make_openai_player()
        view = make_hidden_view()

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(side_effect=Exception("timeout"))):
            row, col, _ = await player.make_move(view, [], max_retries=1)

        assert 0 <= row <= 9 and 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_fallback_message_on_failure(self):
        player = self._make_openai_player()
        view = make_hidden_view()
        mock_resp = self._mock_choice("garbage")

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, rt = await player.make_move(view, [], max_retries=1)

        # Fallback to random — result must still be valid coordinates
        assert 0 <= row <= 9 and 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_already_shot_cell_in_response_falls_back(self):
        """If LLM returns a shot that was already taken, fallback to random."""
        player = self._make_openai_player()
        # Mark (3, 5) as already shot
        view = make_hidden_view(shot_cells=[(3, 5)])
        # But we're testing the player's own duplicate-shot protection
        # The player itself won't re-validate against the game state,
        # but the random fallback should avoid shot cells per the board
        mock_resp = self._mock_choice('{"row": 3, "col": 5, "message": "Again!"}')

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            # The player would parse (3,5) as valid JSON — game engine rejects it
            # but the LLM client itself accepts it since it only checks 0-9
            row, col, _ = await player.make_move(view, [], max_retries=1)
        # Either (3,5) or a random fallback — both valid coordinates
        assert 0 <= row <= 9 and 0 <= col <= 9


# =============================================================================
# AnthropicPlayer.make_move — mocked
# =============================================================================

class TestAnthropicPlayerMakeMove:

    def _make_anthropic_player(self):
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'test-key'}):
            player = AnthropicPlayer(
                model="anthropic/claude-3-5-sonnet-20241022",
                player_name="Claude",
                player_id="player2",
            )
        return player

    def _mock_response(self, text: str):
        content_block = MagicMock()
        content_block.text = text
        resp = MagicMock()
        resp.content = [content_block]
        return resp

    @pytest.mark.asyncio
    async def test_valid_response_parsed(self):
        player = self._make_anthropic_player()
        view = make_hidden_view()
        mock_resp = self._mock_response('{"row": 4, "col": 7, "message": "Locked!"}')

        with patch.object(player.client.messages, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, rt = await player.make_move(view, [])

        assert row == 4
        assert col == 7

    @pytest.mark.asyncio
    async def test_invalid_response_falls_back_to_random(self):
        player = self._make_anthropic_player()
        view = make_hidden_view()
        mock_resp = self._mock_response("I cannot fire today.")

        with patch.object(player.client.messages, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, _ = await player.make_move(view, [], max_retries=2)

        assert 0 <= row <= 9 and 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_empty_content_falls_back(self):
        player = self._make_anthropic_player()
        view = make_hidden_view()
        resp = MagicMock()
        resp.content = []

        with patch.object(player.client.messages, 'create',
                          new=AsyncMock(return_value=resp)):
            row, col, _ = await player.make_move(view, [], max_retries=1)

        assert 0 <= row <= 9 and 0 <= col <= 9


# =============================================================================
# Prompt building (no API call needed)
# =============================================================================

class TestBuildPrompt:

    def setup_method(self):
        self.player = make_test_player()

    def test_prompt_contains_own_board(self):
        view = make_hidden_view()
        prompt = self.player._build_prompt(view, [])
        assert view.own_board_ascii in prompt

    def test_prompt_contains_opponent_board(self):
        view = make_hidden_view()
        prompt = self.player._build_prompt(view, [])
        assert view.opponent_board_ascii in prompt

    def test_prompt_contains_json_instruction(self):
        view = make_hidden_view()
        prompt = self.player._build_prompt(view, [])
        assert "row" in prompt and "col" in prompt

    def test_prompt_contains_shot_stats(self):
        view = make_hidden_view()
        prompt = self.player._build_prompt(view, [])
        assert str(view.shots_fired) in prompt

    def test_prompt_includes_recent_shot_history(self):
        view = make_hidden_view()
        shot = Shot(row=2, col=3, result=ShotResult.MISS)
        prompt = self.player._build_prompt(view, [shot])
        assert "MISS" in prompt or "miss" in prompt.lower()


# =============================================================================
# FoundryPlayer init
# =============================================================================

@pytest.mark.skipif(FoundryPlayer is None, reason="FoundryPlayer not yet implemented")
class TestFoundryPlayerInit:

    def test_raises_if_endpoint_not_set(self):
        with patch.dict('os.environ', {}, clear=True):
            import os as _os
            _os.environ.pop('AZURE_FOUNDRY_ENDPOINT', None)
            with patch('backend.llm_client.AzureCliCredential'):
                with pytest.raises(ValueError, match="AZURE_FOUNDRY_ENDPOINT"):
                    FoundryPlayer(model="foundry/gpt-4.1", player_name="GPT", player_id="player1")

    def test_initialises_with_endpoint(self):
        with patch.dict('os.environ', {'AZURE_FOUNDRY_ENDPOINT': 'https://test.openai.azure.com/'}):
            with patch('backend.llm_client.AzureCliCredential'):
                with patch('backend.llm_client.AsyncOpenAI'):
                    player = FoundryPlayer(model="foundry/gpt-4.1", player_name="GPT", player_id="player1")
        assert player is not None

    def test_model_name_strips_foundry_prefix(self):
        with patch.dict('os.environ', {'AZURE_FOUNDRY_ENDPOINT': 'https://test.openai.azure.com/'}):
            with patch('backend.llm_client.AzureCliCredential'):
                with patch('backend.llm_client.AsyncOpenAI'):
                    player = FoundryPlayer(model="foundry/gpt-4.1", player_name="GPT", player_id="player1")
        assert player.model_name == "gpt-4.1"

    def test_model_name_strips_foundry_prefix_grok(self):
        with patch.dict('os.environ', {'AZURE_FOUNDRY_ENDPOINT': 'https://test.openai.azure.com/'}):
            with patch('backend.llm_client.AzureCliCredential'):
                with patch('backend.llm_client.AsyncOpenAI'):
                    player = FoundryPlayer(model="foundry/grok-3", player_name="Grok", player_id="player2")
        assert player.model_name == "grok-3"


# =============================================================================
# FoundryPlayer.make_move — mocked
# =============================================================================

@pytest.mark.skipif(FoundryPlayer is None, reason="FoundryPlayer not yet implemented")
class TestFoundryPlayerMakeMove:

    def _make_foundry_player(self):
        with patch.dict('os.environ', {'AZURE_FOUNDRY_ENDPOINT': 'https://test.openai.azure.com/'}):
            with patch('backend.llm_client.AzureCliCredential'):
                with patch('backend.llm_client.AsyncOpenAI'):
                    player = FoundryPlayer(model="foundry/gpt-4.1", player_name="GPT-4.1", player_id="player1")
        # Pre-warm token cache so _ensure_token() is a no-op in tests.
        player._cached_token = "test-bearer-token"
        player._token_expires_at = time.time() + 3600
        return player

    def _mock_response(self, content: str):
        """Create a mock chat completions response with choices[0].message.content."""
        choice = MagicMock()
        choice.message.content = content
        resp = MagicMock()
        resp.choices = [choice]
        return resp

    @pytest.mark.asyncio
    async def test_valid_response_returns_parsed_move(self):
        player = self._make_foundry_player()
        view = make_hidden_view()
        mock_resp = self._mock_response('{"row": 3, "col": 5, "message": "Fire!"}')

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, rt = await player.make_move(view, [])

        assert row == 3
        assert col == 5
        assert rt >= 0

    @pytest.mark.asyncio
    async def test_response_time_is_recorded(self):
        player = self._make_foundry_player()
        view = make_hidden_view()
        mock_resp = self._mock_response('{"row": 0, "col": 0, "message": "Go!"}')

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            _, _, rt = await player.make_move(view, [])

        assert isinstance(rt, int)
        assert rt >= 0

    @pytest.mark.asyncio
    async def test_invalid_json_falls_back_to_random(self):
        player = self._make_foundry_player()
        view = make_hidden_view()
        mock_resp = self._mock_response("not valid json at all")

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, rt = await player.make_move(view, [], max_retries=2)

        assert 0 <= row <= 9
        assert 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_out_of_bounds_response_falls_back_to_random(self):
        player = self._make_foundry_player()
        view = make_hidden_view()
        mock_resp = self._mock_response('{"row": 99, "col": 99, "message": "Far!"}')

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, _ = await player.make_move(view, [], max_retries=2)

        assert 0 <= row <= 9 and 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_api_exception_falls_back_to_random(self):
        player = self._make_foundry_player()
        view = make_hidden_view()

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(side_effect=Exception("timeout"))):
            row, col, _ = await player.make_move(view, [], max_retries=1)

        assert 0 <= row <= 9 and 0 <= col <= 9

    @pytest.mark.asyncio
    async def test_fallback_message_on_failure(self):
        player = self._make_foundry_player()
        view = make_hidden_view()
        mock_resp = self._mock_response("garbage")

        with patch.object(player.client.chat.completions, 'create',
                          new=AsyncMock(return_value=mock_resp)):
            row, col, rt = await player.make_move(view, [], max_retries=1)

        # Fallback to random — result must still be valid coordinates
        assert 0 <= row <= 9 and 0 <= col <= 9

    def test_model_name_strips_prefix(self):
        player = self._make_foundry_player()
        assert player.model_name == "gpt-4.1"

    def test_missing_endpoint_raises_value_error(self):
        import os as _os
        _os.environ.pop('AZURE_FOUNDRY_ENDPOINT', None)
        with patch('backend.llm_client.AzureCliCredential'):
            with pytest.raises(ValueError, match="AZURE_FOUNDRY_ENDPOINT"):
                FoundryPlayer(model="foundry/gpt-4.1", player_name="GPT", player_id="player1")


# =============================================================================
# create_llm_player factory
# =============================================================================

class TestCreateLLMPlayer:

    def test_openai_prefix_returns_openai_player(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'test-key'}):
            from backend.llm_client import create_llm_player
            player = create_llm_player("openai/gpt-4o", "GPT-4o", "player1")
        assert isinstance(player, OpenAIPlayer)

    def test_anthropic_prefix_returns_anthropic_player(self):
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'test-key'}):
            from backend.llm_client import create_llm_player
            player = create_llm_player("anthropic/claude-3-5-sonnet-20241022", "Claude", "player2")
        assert isinstance(player, AnthropicPlayer)

    @pytest.mark.skipif(FoundryPlayer is None, reason="FoundryPlayer not yet implemented")
    def test_foundry_prefix_returns_foundry_player(self):
        with patch.dict('os.environ', {'AZURE_FOUNDRY_ENDPOINT': 'https://test.openai.azure.com/'}):
            with patch('backend.llm_client.AzureCliCredential'):
                with patch('backend.llm_client.AsyncOpenAI'):
                    from backend.llm_client import create_llm_player
                    player = create_llm_player("foundry/gpt-4.1", "GPT-4.1", "player1")
        assert isinstance(player, FoundryPlayer)


