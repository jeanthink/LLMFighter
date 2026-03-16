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

---

## Session 1 Backend Decisions — Borodin

**Date:** 2025-07  
**Author:** Borodin (Backend Dev)  
**Status:** Approved (6 bugs fixed, all tests passing)

### Decision 1: Full UUID for game_id

**Decision:** Use the full 36-char UUID string for `game_id` instead of the first 8 characters.

**Rationale:** The original `str(uuid.uuid4())[:8]` had roughly 1-in-4-billion collision probability per game, which is unacceptably high once the game accumulates history. Full UUIDs are collision-free in practice.

**Confirmed by:** Jones (Tester) — test_create_game_returns_full_uuid validates this

---

### Decision 2: Sunk ships rendered as 'X' on opponent board

**Decision:** Distinguish fully-sunk ship cells (`X`) from live hits (`H`) in the opponent board ASCII rendering.

**Rationale:** The architecture doc says "only shows sunk ships on opponent's board." Once a ship is sunk, all its cells were explicitly shot by the player — no new information leaks. Using `X` vs `H` helps the LLM recognize which sections of the board are cleared vs still worth hunting around. This is security-safe because we only expose cells that the player's own shots found.

**Confirmed by:** Jones (Tester) — test_hidden_board_opponent_view_sunk_ships validates 'X' for sunk, 'H' for live hits; confirms 'S' never leaks

---

### Decision 3: player_id tracked in LLMPlayer

**Decision:** Added `player_id` parameter to `LLMPlayer.__init__()` and `create_llm_player()`. Used `player_id` (not `player_name`) to filter opponent chat messages in prompt building.

**Rationale:** The original code compared `c.player` (player ID like "player1") against `self.player_name` (display name like "GPT-4o") — they never match, so ALL chat messages were incorrectly included as "opponent chats." Using `player_id` fixes the filter correctness.

**Confirmed by:** Jones (Tester) — test_llm_player_init_stores_player_id validates player_id parameter

---

### Decision 4: LLM timeout wired from environment

**Decision:** Both `OpenAIPlayer` and `AnthropicPlayer` pass `timeout=LLM_TIMEOUT_SECONDS` to their respective async clients. The value defaults to 30s and is configurable via `LLM_TIMEOUT_SECONDS` env var.

**Rationale:** Without a timeout, a hanging LLM API call would stall the game loop indefinitely, blocking all WebSocket clients.

---

### Decision 5: Removed unused dependencies

**Decision:** Removed `uuid6` (unused — standard `uuid` is sufficient) and `aiohttp` (unused — openai and anthropic SDKs use `httpx`). Bumped `anthropic>=0.20.0` as required.

**Rationale:** Lean dependency trees reduce installation time, attack surface, and version conflict risk.

---

### Decision 6: Markdown code-block stripping in response parser

**Decision:** Added a regex pre-step to strip ` ```json ` fences before extracting JSON from LLM responses.

**Rationale:** Many LLMs (especially Claude) wrap JSON in markdown code blocks by default even when instructed not to. Stripping them before the JSON regex makes parsing more robust without changing the retry logic.

**Confirmed by:** Jones (Tester) — test_parse_response_markdown_code_blocks validates stripping

---

## Session 1 Testing Decisions — Jones

**Date:** 2025-07  
**Author:** Jones (Tester)  
**Status:** Approved (155 passing tests)

### Decision 1: Deterministic Fixtures Over Random Placement

**Context:** Test fleets could use the game engine's random `_place_ships` to set up games, matching production behaviour closely.

**Decision:** Use hand-coded ship positions in all test fixtures. The `build_player()` helper in `conftest.py` places ships at pre-specified cells.

**Rationale:** Hidden-board tests must assert the *absence* of specific symbols at specific cells. If ship positions are random, we cannot write precise assertions like "cell (0,5) must show '.' before shot" — we'd have to introspect the random state. Determinism makes tests self-documenting and failure messages precise.

**Downside acknowledged:** Does not test that `_place_ships` itself is used correctly in production (covered separately by `test_all_ships_placed_random` tests that use random placement and check structural invariants).

---

### Decision 2: 'X' Is the Sunk-Ship Symbol — Tests Reflect This

**Context:** Architecture.md says sunk ships are intentionally revealed. The code uses 'X' for sunk ship cells in `_render_opponent_board`, not 'H'.

**Decision:** Hidden-board tests assert 'X' for sunk cells, 'H' for live hits. The allowed-symbol set is `{'.', 'H', 'M', 'X'}`.

**Rationale:** Testing 'H' would pass with a broken implementation that reveals ship shapes via 'S' as long as the count is right. Using the real symbol set confirms the exact rendering contract.

**Security note:** 'X' cells are intentional disclosure (sunk ships are public knowledge in Battleship). The critical invariant — that 'S' never appears on the opponent board — is tested explicitly.

---

### Decision 3: Mock game_loop in API Tests, Not create_llm_player

**Context:** `POST /api/game/{id}/start` spawns a background task that creates LLM clients and calls external APIs.

**Decision:** Patch `backend.main.game_loop` with an `async def _noop_loop(gid): pass` rather than patching `create_llm_player`.

**Rationale:** Patching `game_loop` at the highest level avoids the entire LLM call chain and is cleaner. It also means we test the real `game_engine.start_game()` path (which sets `status = IN_PROGRESS`) without triggering network calls.

---

### Decision 4: pytest-asyncio with asyncio_mode = "auto" via pyproject.toml

**Context:** Many tests are async (API tests, LLM client tests). pytest-asyncio must know how to handle them.

**Decision:** Added `[tool.pytest.ini_options] asyncio_mode = "auto"` to `pyproject.toml` rather than decorating every async test with `@pytest.mark.asyncio`.

**Rationale:** Less boilerplate, easier to add new async tests. Requires pytest-asyncio >= 0.21 (added to requirements.txt).

---

### Decision 5: 155 Tests Across 5 Files — No Integration Tests Yet

**Context:** This suite covers unit and light integration testing of all backend components. WebSocket event flow was excluded.

**Decision:** WebSocket tests are deferred. The current suite covers game engine, hidden board, LLM client (mocked), metrics, and REST API.

**Rationale:** WebSocket testing requires either a real running server or a test WebSocket client. The REST API tests already validate game lifecycle changes. WebSocket tests can be added in a future session using `websockets` or `starlette.testclient`.

---

## Session 1 Frontend Decisions — Ryan

**Date:** 2025-07  
**Author:** Ryan (Frontend Dev)  
**Status:** Approved (architecture complete, ready for integration)

### Decision 1: Canvas for Missile Arcs, DOM for Particles

**Decision:** Use a full-page `<canvas>` overlay for missile arc animation, and separate DOM `div.effects-layer` for explosion/splash particles.

**Rationale:** CSS animations can't cleanly express a quadratic bezier arc with a glowing trail. Canvas gives pixel-perfect control. Conversely, DOM particles (using Web Animations API) are easier to instance-manage and can use CSS box-shadows for glow — avoiding the need to manually draw glowing circles on canvas every frame.

---

### Decision 2: AnimationQueue Serializes Moves

**Decision:** All `move_made` events are processed through a Promise-based `AnimationQueue` — missile, impact, explosion/splash, cell update all happen sequentially before the next move is dequeued.

**Rationale:** In fast games, moves arrive from the WebSocket faster than animations play. Without a queue, multiple missiles would fly simultaneously and board state would get out of sync with visuals. The queue ensures every move is dramatically presented one at a time.

**Trade-off:** There will be visual lag behind real game time in very fast games. This is acceptable — the spectator experience should feel cinematic, not instant.

---

### Decision 3: O(1) Cell Lookup by ID

**Decision:** Each board cell gets `id="${boardId}-${row}-${col}"` (e.g. `board1-3-5`). All lookup done via `getElementById` — no index arithmetic.

**Rationale:** The original stub used `boardEl.children[cellIndex]` with the formula `(row+1)*11 + (col+1)`. This is fragile — any DOM change (re-render mid-game, extra elements) breaks it. ID-based lookup is O(1), robust, and self-documenting.

---

### Decision 4: Board Shows Enemy Waters Only (Fog of War)

**Decision:** Both `board1` and `board2` show only shot results (hits/misses/sunk). Ships are not pre-rendered. If the backend sends `ship_positions` in the `move_made` sunk event, the full ship can be revealed — the code handles this but doesn't require it.

**Rationale:** Matches the architecture spec. The spectator experience maintains the same fog-of-war tension the LLMs experience.

---

### Decision 5: Orbitron + Share Tech Mono Typography

**Decision:** Import Orbitron (headers, labels, values) and Share Tech Mono (body text, chat, model names) from Google Fonts.

**Rationale:** These fonts have the right military/terminal aesthetic for a naval combat theme. Both degrade gracefully to `monospace` system fonts if Google Fonts is unavailable (local dev with no internet, etc.).

---

### Decision 6: WebSocket Reconnect with Exponential Backoff

**Decision:** `WebSocketManager` automatically reconnects on unexpected disconnect, doubling the delay each attempt (1s → 2s → 4s → … → 16s cap).

**Rationale:** LLM games run for several minutes. Network blips shouldn't kill the spectator experience. The manager disconnects cleanly (no reconnect) on `game_over` or explicit `disconnect()` call.

---

### Decision 7: Static Classes for Stateless UI Modules

**Decision:** `BoardRenderer`, `MetricsDisplay`, `Controls` are static classes (no instances). `ChatFeed`, `EffectsEngine`, `WebSocketManager`, `AnimationQueue` are instantiated once.

**Rationale:** DOM manipulation modules that hold no state of their own don't need instances — static methods read cleaner. Modules that do hold state (canvas context, queue array, WS handle, feed element ref) are properly instantiated.

---

## Governance

- All meaningful changes require team consensus
- Document architectural decisions here
- Keep history focused on work, decisions focused on direction.
