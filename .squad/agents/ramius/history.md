# ramius — Project History

**Project:** LLMFighter
**Stack:** Python (FastAPI) backend, HTML/CSS/JavaScript frontend, WebSockets for real-time
**What it does:** A naval Battleship game where two LLMs compete. Users watch in a visually stunning web interface with ship animations, explosion effects, live metrics, and LLM chat feed.
**User:** Jackie (jackiesats)
**Key constraints:** Hidden board (LLMs never see opponent ships), real-time WebSockets, dark naval theme with animations, live metrics, LLM chat during combat.

## Learnings

### Session 1: Initial Scaffold (2024)

**Architecture Created:**
- `architecture.md` — Complete system design doc with data models, event schemas, game loop design
- `requirements.txt` — Python dependencies (fastapi, uvicorn, openai, anthropic, pydantic, websockets)
- `.env.example` — Environment template with all config vars

**Backend Files (`backend/`):**
- `models.py` — All Pydantic models including the critical `HiddenBoardView` that enforces the hidden board constraint
- `game.py` — Complete Battleship engine (10x10 grid, standard fleet, random placement, shot validation, win detection, hidden view generation)
- `llm_client.py` — LLM abstraction with `OpenAIPlayer` and `AnthropicPlayer` implementations, prompt engineering, retry logic
- `metrics.py` — Per-player metrics and win probability calculation
- `main.py` — FastAPI app with REST endpoints and WebSocket, async game loop as background task

**Frontend Files (`frontend/`):**
- `index.html` — Complete HTML with two boards, metrics panels, chat feed, control panel, winner overlay
- `style.css` — Dark naval theme (deep blues, cyan accents, glowing effects, animations)
- `app.js` — WebSocket client, board rendering, missile/explosion animations, metrics live update

**Key Patterns:**
- `HiddenBoardView` is the ONLY way LLMs receive board state — enforces hidden board constraint
- Game loop runs as `asyncio.create_task()` triggered by `/api/game/{id}/start`
- WebSocket broadcasts: `game_started`, `move_made`, `chat_message`, `metrics_update`, `game_over`
- LLM providers abstracted via `LLMPlayer` ABC with factory function `create_llm_player()`
- Model format: `provider/model-name` (e.g., `openai/gpt-4o`, `anthropic/claude-3-5-sonnet-20241022`)

**Run Command:**
```bash
uvicorn backend.main:app --reload
```
