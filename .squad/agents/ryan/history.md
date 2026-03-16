# ryan — Project History

**Project:** LLMFighter
**Stack:** Python (FastAPI) backend, HTML/CSS/JavaScript frontend, WebSockets for real-time
**What it does:** A naval Battleship game where two LLMs compete. Users watch in a visually stunning web interface with ship animations, explosion effects, live metrics, and LLM chat feed.
**User:** Jackie (jackiesats)
**Key constraints:** Hidden board (LLMs never see opponent ships), real-time WebSockets, dark naval theme with animations, live metrics, LLM chat during combat.

## Learnings

### Session 1 — Full Frontend Build

**Design decisions:**
- Used Orbitron (military/display) + Share Tech Mono (terminal readouts) from Google Fonts for authentic naval aesthetic. Both have graceful fallbacks to system monospace.
- Chose `canvas` overlay (`#missile-canvas`) for missile arc animation — gives precise bezier curve control with glowing trail, impossible cleanly with CSS alone.
- DOM `effects-layer` div handles explosion particles and splash rings separately from canvas so they can use CSS `animation` with `fill: forwards` without managing canvas state.

**Animation approach:**
- `AnimationQueue` (Promise-based) serializes all move animations so missile → impact → explosion all complete before the next move renders. Prevents visual chaos in fast games.
- Missile: quadratic bezier arc with control point lifted above midpoint. Uses `requestAnimationFrame` with ease-in-out quad. Glowing cyan trail drawn as fading circles.
- Explosion: 16 DOM particles animated with Web Animations API — each at a random angle, random distance, random color (red/orange/white). Central radial-gradient flash for wow factor.
- Splash: 3 expanding rings + 6 tiny water droplets in a radial burst.
- `sunkShake` CSS keyframe shakes the hit cell horizontally — applied per-cell on ship sunk.

**Component structure:**
- `GameState` — pure data, no DOM. Tracks boards as 2D arrays, sunk ship sets.
- `AnimationQueue` — serializes Promises using a flush loop. Non-blocking — callers can `await queue.enqueue(...)`.
- `WebSocketManager` — exponential backoff reconnect (1s → 16s). Disconnects cleanly on game over.
- `BoardRenderer` — static class. Each cell has `id="${boardId}-${r}-${c}"` for O(1) lookup (no traversal math bugs).
- `MetricsDisplay` — static class, pure DOM updates with safe null checks.
- `ChatFeed` — auto-scroll, formatted timestamps, per-player border accent colors.
- `Controls` — static class managing all status bar, turn indicator, badge, connection, winner overlay state.
- `EffectsEngine` — canvas + DOM particles. Canvas resizes on window resize.

**Board layout:**
- CSS Grid: `22px repeat(10, var(--cell-size))` × 11 rows. Cell IDs used for O(1) lookup instead of index math.
- Row labels 1–10 (not 0–9), column labels A–J.

**Known extension points:**
- `ship_positions` in `move_made` event → `BoardRenderer.markShipSunk()` ready to reveal full sunk ship.
- Fleet icons panel ready to gray-out ships as they're sunk.
- `data.player1.model` displayed under player name.

### Cross-team Validation — Session 1

**Borodin (Backend Dev) completed hardening:**
- 6 critical bugs fixed (chat filter, UUID truncation, sunk cell rendering, LLM timeout, markdown parsing, dependencies)
- All backend modules now production-ready

**Jones (Tester) validated entire backend:**
- 155 passing tests across 5 files
- Full game engine, hidden board, LLM client, metrics, and API coverage
- Frontend can safely integrate with stable backend API

**Frontend architecture ready for WebSocket integration and live game testing.**
