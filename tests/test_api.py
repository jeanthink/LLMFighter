"""
Tests for FastAPI REST endpoints (main.py).

Uses httpx.AsyncClient with ASGITransport — no real server started.
The game_engine global is shared, so each test cleans up after itself.
The game_loop background task is mocked out to avoid LLM API calls.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, patch

import httpx
from httpx import ASGITransport

from backend.main import app
from backend.game import game_engine
from backend.models import GameStatus


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture(autouse=True)
def clean_game_engine():
    """Clear all games before and after every test to prevent bleed-over."""
    game_engine.games.clear()
    yield
    game_engine.games.clear()


@pytest.fixture
async def client():
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as c:
        yield c


NEW_GAME_PAYLOAD = {
    "player1_model": "openai/gpt-4o",
    "player2_model": "anthropic/claude-3-5-sonnet-20241022",
    "player1_name": "GPT-4o",
    "player2_name": "Claude-3.5",
}


# =============================================================================
# POST /api/game/new
# =============================================================================

class TestCreateGame:

    @pytest.mark.asyncio
    async def test_create_game_returns_200(self, client):
        resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_create_game_returns_game_id(self, client):
        resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        data = resp.json()
        assert "game_id" in data
        assert isinstance(data["game_id"], str)
        assert len(data["game_id"]) > 0

    @pytest.mark.asyncio
    async def test_create_game_status_is_waiting(self, client):
        resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        data = resp.json()
        assert data["status"] == "waiting"

    @pytest.mark.asyncio
    async def test_create_game_with_custom_names(self, client):
        payload = {
            "player1_model": "openai/gpt-4o",
            "player2_model": "openai/gpt-4o",
            "player1_name": "Alpha",
            "player2_name": "Beta",
        }
        resp = await client.post("/api/game/new", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert "game_id" in data

    @pytest.mark.asyncio
    async def test_create_game_with_defaults(self, client):
        """Empty body should use default model names."""
        resp = await client.post("/api/game/new", json={})
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_two_games_have_different_ids(self, client):
        resp1 = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        resp2 = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        id1 = resp1.json()["game_id"]
        id2 = resp2.json()["game_id"]
        assert id1 != id2


# =============================================================================
# GET /api/game/{game_id}
# =============================================================================

class TestGetGame:

    @pytest.mark.asyncio
    async def test_get_existing_game_returns_200(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        get_resp = await client.get(f"/api/game/{game_id}")
        assert get_resp.status_code == 200

    @pytest.mark.asyncio
    async def test_get_nonexistent_game_returns_404(self, client):
        resp = await client.get("/api/game/doesnotexist")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_get_game_returns_correct_id(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        get_resp = await client.get(f"/api/game/{game_id}")
        assert get_resp.json()["game_id"] == game_id

    @pytest.mark.asyncio
    async def test_get_game_returns_waiting_status(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        get_resp = await client.get(f"/api/game/{game_id}")
        assert get_resp.json()["status"] == "waiting"

    @pytest.mark.asyncio
    async def test_get_game_returns_player_info(self, client):
        payload = {**NEW_GAME_PAYLOAD, "player1_name": "GPT", "player2_name": "Claude"}
        create_resp = await client.post("/api/game/new", json=payload)
        game_id = create_resp.json()["game_id"]

        get_resp = await client.get(f"/api/game/{game_id}")
        data = get_resp.json()
        assert data["player1"]["name"] == "GPT"
        assert data["player2"]["name"] == "Claude"

    @pytest.mark.asyncio
    async def test_get_game_turn_count_starts_zero(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        get_resp = await client.get(f"/api/game/{game_id}")
        assert get_resp.json()["turn_count"] == 0

    @pytest.mark.asyncio
    async def test_get_game_winner_null_at_start(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        get_resp = await client.get(f"/api/game/{game_id}")
        assert get_resp.json()["winner"] is None


# =============================================================================
# POST /api/game/{game_id}/start
# =============================================================================

class TestStartGame:

    @pytest.mark.asyncio
    async def test_start_nonexistent_game_returns_404(self, client):
        resp = await client.post("/api/game/nonexistent/start")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_start_game_returns_started_status(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        # Mock the game loop so it doesn't try to call LLM APIs
        async def _noop_loop(gid):
            pass

        with patch("backend.main.game_loop", new=_noop_loop):
            start_resp = await client.post(f"/api/game/{game_id}/start")

        assert start_resp.status_code == 200
        data = start_resp.json()
        assert data["status"] == "started"
        assert data["game_id"] == game_id

    @pytest.mark.asyncio
    async def test_start_game_changes_state_to_in_progress(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        async def _noop_loop(gid):
            pass

        with patch("backend.main.game_loop", new=_noop_loop):
            await client.post(f"/api/game/{game_id}/start")

        get_resp = await client.get(f"/api/game/{game_id}")
        assert get_resp.json()["status"] == "in_progress"

    @pytest.mark.asyncio
    async def test_start_already_in_progress_game_returns_400(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        async def _noop_loop(gid):
            pass

        with patch("backend.main.game_loop", new=_noop_loop):
            await client.post(f"/api/game/{game_id}/start")
            second = await client.post(f"/api/game/{game_id}/start")

        assert second.status_code == 400

    @pytest.mark.asyncio
    async def test_start_finished_game_returns_400(self, client):
        create_resp = await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        game_id = create_resp.json()["game_id"]

        # Manually mark game as finished
        game = game_engine.get_game(game_id)
        game.status = GameStatus.FINISHED

        resp = await client.post(f"/api/game/{game_id}/start")
        assert resp.status_code == 400


# =============================================================================
# Health check
# =============================================================================

class TestHealthCheck:

    @pytest.mark.asyncio
    async def test_health_check_returns_200(self, client):
        resp = await client.get("/health")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_health_check_reports_active_games(self, client):
        await client.post("/api/game/new", json=NEW_GAME_PAYLOAD)
        resp = await client.get("/health")
        data = resp.json()
        assert data["active_games"] >= 1
        assert data["status"] == "healthy"
