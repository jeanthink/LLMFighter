# jones — Project History

**Project:** LLMFighter
**Stack:** Python (FastAPI) backend, HTML/CSS/JavaScript frontend, WebSockets for real-time
**What it does:** A naval Battleship game where two LLMs compete. Users watch in a visually stunning web interface with ship animations, explosion effects, live metrics, and LLM chat feed.
**User:** Jackie (jackiesats)
**Key constraints:** Hidden board (LLMs never see opponent ships), real-time WebSockets, dark naval theme with animations, live metrics, LLM chat during combat.

## Learnings

### Session 1 — Test Suite Build

**What I read:** All 6 backend files (game.py, models.py, llm_client.py, metrics.py, main.py, plus architecture.md).

**Key discoveries:**

1. **Sunk ships render as 'X', not 'H'** — `_render_opponent_board` distinguishes between a hit on a live ship ('H') and a hit that is part of a fully sunk ship ('X'). The architecture.md said sunk ships are intentionally revealed, and the code confirms this with 'X'. My initial tests incorrectly expected 'H'.

2. **`LLMPlayer.__init__` takes `player_id`** — The actual constructor signature is `(model, player_name, player_id)`. The architecture doc didn't show this; only reading the source revealed it.

3. **`_render_opponent_board` is structurally safe** — It never reads `opponent.board.cells[r][c].has_ship`; it only iterates over `player.shots_fired`. So ship positions can't be leaked by construction. Tests confirm this formally.

4. **`win_probability` is clamped to [5.0, 95.0]** — Not a round [0, 100]; edge cases at full-victory must still return ≤ 95.0.

5. **`all_ships_sunk` vacuously true for empty fleet** — `all(...)` returns True for an empty list. Not a bug but worth knowing for edge-case tests.

6. **`game_engine` is a module-level singleton in both `game.py` and `main.py`** — API tests must clear `game_engine.games` between tests or they bleed state.

7. **`game_loop` must be mocked in API tests** — Without mocking, `POST /start` would try to create real LLM clients (requiring API keys) and fail.

**Test patterns established:**
- Deterministic fixtures using `build_player()` with hand-coded ship positions so hidden-board tests know exactly which cells to check.
- `parse_board_grid()` helper that converts ASCII boards to `{(row,col): symbol}` dicts for precise cell-level assertions.
- `_TestPlayer` concrete subclass of `LLMPlayer` to test base-class methods without API keys.
- `autouse=True` fixture in test_api.py to clear `game_engine.games` before/after each test.
- Patching `backend.main.game_loop` with an async no-op for start-game API tests.

**Test patterns established:**
- Deterministic fixtures using `build_player()` with hand-coded ship positions so hidden-board tests know exactly which cells to check.
- `parse_board_grid()` helper that converts ASCII boards to `{(row,col): symbol}` dicts for precise cell-level assertions.
- `_TestPlayer` concrete subclass of `LLMPlayer` to test base-class methods without API keys.
- `autouse=True` fixture in test_api.py to clear `game_engine.games` before/after each test.
- Patching `backend.main.game_loop` with an async no-op for start-game API tests.

**Edge cases found and tested:**
- Empty `shots_fired` → accuracy = 0.0 (no division by zero)
- Win probability clamped at 5/95 even in extreme health imbalance  
- `all_ships_sunk` with deterministic fleet (not vacuously true — all 5 ships present)
- Sunk ship cells ('X') are NOT 'S' — satisfies no-leak requirement even for revealed ships
- Duplicate shots detected via `shots_fired` list scan
- Boundary coordinates (0,0) and (9,9) explicitly validated as legal

### Cross-team Validation — Session 1

**Borodin (Backend Dev) confirmed:**
- All 6 backend bugs fixed and verified by test suite
- Chat filter now correctly uses `player_id` parameter (not `player_name`)
- Sunk cell rendering uses 'X' for fully sunk ships (matches board rendering logic)
- LLM timeout wiring complete, configurable via `LLM_TIMEOUT_SECONDS` env var
- Markdown code-block stripping in JSON parser robust to Claude-style responses
- Full 36-char UUIDs in use, no collision risk

**All backend modules production-ready. 155 tests passing.**
