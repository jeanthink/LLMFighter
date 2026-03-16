# borodin — Project History

**Project:** LLMFighter
**Stack:** Python (FastAPI) backend, HTML/CSS/JavaScript frontend, WebSockets for real-time
**What it does:** A naval Battleship game where two LLMs compete. Users watch in a visually stunning web interface with ship animations, explosion effects, live metrics, and LLM chat feed.
**User:** Jackie (jackiesats)
**Key constraints:** Hidden board (LLMs never see opponent ships), real-time WebSockets, dark naval theme with animations, live metrics, LLM chat during combat.

## Learnings

### Session 1 — Backend production-readiness pass

**What I found:**
- Ramius's scaffold was structurally solid: game engine, hidden board view, WebSocket manager, async game loop, and Pydantic models were all correct in architecture.
- Six concrete bugs/gaps needed fixing:

**What I fixed:**

1. **Chat filter bug (critical):** `llm_client.py` filtered "opponent" chat by comparing `c.player` (player ID, e.g. "player1") against `self.player_name` (display name, e.g. "GPT-4o"). They could never match, so ALL messages were labelled as opponent chats. Fixed by storing `player_id` in `LLMPlayer` and filtering on `c.player != self.player_id`.

2. **game_id truncation:** `GameState.game_id` used `str(uuid.uuid4())[:8]` — 8 hex chars with real collision risk. Changed to full 36-char UUID.

3. **Sunk ship rendering:** `_render_opponent_board()` showed `H` for all hits, including cells that are part of a fully sunk ship. Changed to show `X` for sunk-ship cells vs `H` for live hits. Security-safe because those cells were explicitly shot by the player.

4. **LLM timeout not wired:** `AsyncOpenAI` and `AsyncAnthropic` were constructed without a timeout, risking infinite game-loop stalls. Fixed by passing `timeout=LLM_TIMEOUT_SECONDS` to both clients.

5. **Markdown code-block stripping:** `_parse_response()` would fail on responses like `\`\`\`json\n{...}\n\`\`\`` which many models emit by default. Added a regex strip before JSON extraction.

6. **Dependency cleanup:** Removed `uuid6` (unused), `aiohttp` (unused), bumped `anthropic>=0.20.0` per spec.

**Key patterns established:**
- `player_id` is the source of truth for player identity in game logic; `player_name` is display-only.
- `HiddenBoardView` is the single gate for all LLM-visible board state — no direct board access from llm_client.
- All LLM fallback (random move) is routed through `_get_random_valid_move(hidden_view)` which parses only the opponent board's `.` cells — safe from already-shot positions.
- Full UUID game IDs are the right default; short IDs belong only in user-facing display layers.

### Cross-team Validation — Session 1

**Jones (Tester) confirmed:**
- Sunk cell rendering uses 'X', not 'H' — `test_hidden_board_opponent_view_sunk_ships` validates this
- Chat filter correctly uses `player_id` — `test_llm_player_init_stores_player_id` confirms parameter
- Full 36-char UUIDs in game_id — `test_create_game_returns_full_uuid` validates collision-free design
- Markdown code-block stripping works as expected — `test_parse_response_markdown_code_blocks` passes
- LLM timeout wiring is in place — no game-loop stalls from hanging API calls

**All 6 backend bugs validated by 155 passing tests. Backend production-ready.**

### Session 2 — Ship position events for viewer

**Problem:** `GameStartedEvent` had no ship layout data — frontend received player info but couldn't render fleets on the boards.

**What I added:**

1. **`GameStartedEvent`** — two new fields:
   - `player1_ships: List[dict]` — `[{"name": "Carrier", "positions": [[r,c], ...]}, ...]`
   - `player2_ships: List[dict]`
   Both viewer-only; hidden-board constraint (LLMs never see opponent ships) is untouched.

2. **`MoveMadeEvent`** — one new optional field:
   - `ship_positions: Optional[List[List[int]]]` — `[[row, col], ...]` populated only when `ship_sunk=true`, otherwise `null`.

3. **`GameEngine.get_player_ship_positions(player)`** — new method that reads `player.ships` and serializes positions as `[[row, col]]` lists (not tuples) for JSON compatibility.

4. **`main.py`** — both `GameStartedEvent` broadcasts (game loop start AND late-join WebSocket reconnect) now pass `player1_ships`/`player2_ships`. `MoveMadeEvent` now looks up the sunk ship from the opponent's ship list and sets `ship_positions`.

**Key constraint:** These fields go only to viewer WebSocket messages. `HiddenBoardView` (LLM-facing) is unchanged — hidden-board rule intact.

