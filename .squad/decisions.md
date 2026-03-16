# Squad Decisions

## Active Decisions

### Architecture Decision: LLMFighter Initial Design

**Date:** 2024  
**Author:** Ramius (Lead/Architect)  
**Status:** Approved

#### Summary

Complete architecture and scaffold for LLMFighter — a real-time web application where two LLMs compete in Battleship.

#### Decisions Made

**1. Hidden Board Constraint Implementation**

Decision: Create a dedicated `HiddenBoardView` class that is the ONLY way LLMs receive board state.

Rationale: This is the critical security constraint. By encapsulating the hidden view generation in a single class, we ensure no accidental leakage of opponent ship positions.

Implementation:
- `backend/game.py` contains `get_hidden_board_view()` method
- Returns ASCII board representations where opponent ships are NEVER shown
- LLM sees own ships + opponent's shots on own board
- LLM sees only hit/miss markers on opponent board, never ship positions

**2. Game Loop Architecture**

Decision: Run game loop as async background task (`asyncio.create_task()`) triggered by REST endpoint.

Rationale: Keeps the main API responsive while game runs. WebSocket broadcasts keep all clients in sync.

Flow:
1. POST `/api/game/{id}/start` triggers `game_loop()` background task
2. Loop: get hidden view → call LLM → validate → apply → broadcast → switch player
3. Broadcasts `move_made`, `chat_message`, `metrics_update` events
4. On win: broadcast `game_over`, exit loop

**3. LLM Provider Abstraction**

Decision: Abstract LLM providers via `LLMPlayer` base class with `OpenAIPlayer` and `AnthropicPlayer` implementations.

Rationale: Easy to add new providers. Factory function `create_llm_player()` handles instantiation.

Model format: `provider/model-name` (e.g., `openai/gpt-4o`)

**4. WebSocket Event Schema**

Decision: Typed Pydantic models for all WebSocket events.

Events:
- `game_started` — players info, first player
- `move_made` — player, position, result (hit/miss/sunk), next player, turn number
- `chat_message` — player, message, timestamp
- `metrics_update` — both players' stats (accuracy, shots, hits, response time, win probability)
- `game_over` — winner, total turns, final metrics

**5. Frontend Architecture**

Decision: Vanilla HTML/CSS/JS with no build step.

Rationale: Simplicity. No npm, no bundler. Just serve static files via FastAPI's `StaticFiles`.

Key features:
- CSS animations for missiles, explosions, splashes
- Real-time metric updates via WebSocket
- Chat feed with LLM tactical messages

**6. Configuration**

Decision: All config via environment variables.

Variables:
- `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` — API keys
- `DEFAULT_OPENAI_MODEL`, `DEFAULT_ANTHROPIC_MODEL` — default models
- `TURN_DELAY_MS` — pause between turns (1500ms default)
- `MAX_MOVE_RETRIES` — retry invalid LLM moves (3 default)

#### Trade-offs

- **In-memory storage:** Games are lost on restart. Acceptable for MVP, add database later.
- **No authentication:** Anyone can create games. Add auth for production.
- **Turn delay hardcoded:** 1.5s works for viewing but could be configurable per game.

## Governance

- All meaningful changes require team consensus
- Document architectural decisions here
- Keep history focused on work, decisions focused on direction.
