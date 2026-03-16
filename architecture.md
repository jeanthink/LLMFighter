# LLMFighter — System Architecture

## Overview

LLMFighter is a real-time web application where two Large Language Models (LLMs) compete in classic naval Battleship. The system enforces strict information hiding — each LLM only sees its own board state and its shot history against the opponent, never the opponent's ship positions.

## System Components

```
┌─────────────────────────────────────────────────────────────────┐
│                         Browser (Frontend)                       │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐ ┌─────────────┐│
│  │ Board View  │ │ Board View  │ │  Metrics    │ │  Chat Feed  ││
│  │  Player 1   │ │  Player 2   │ │   Panel     │ │             ││
│  └─────────────┘ └─────────────┘ └─────────────┘ └─────────────┘│
│                         ↑ WebSocket                              │
└─────────────────────────────────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                    FastAPI Backend                               │
│  ┌─────────────────┐  ┌──────────────┐  ┌────────────────────┐  │
│  │   Game Engine   │  │  LLM Client  │  │  Metrics Tracker   │  │
│  │  (game.py)      │  │ (llm_client) │  │   (metrics.py)     │  │
│  └─────────────────┘  └──────────────┘  └────────────────────┘  │
│                              │                                   │
│                              ▼                                   │
│                     ┌────────────────┐                          │
│                     │ LLM Providers  │                          │
│                     │ OpenAI/Anthropic│                          │
│                     └────────────────┘                          │
└─────────────────────────────────────────────────────────────────┘
```

## Data Models

### Core Game Models

#### Ship
```python
Ship {
    name: str           # "Carrier", "Battleship", etc.
    size: int           # 5, 4, 3, 3, 2
    positions: List[Tuple[int, int]]  # [(row, col), ...]
    hits: Set[Tuple[int, int]]        # positions that have been hit
    is_sunk: bool       # computed: len(hits) == size
}
```

#### Cell
```python
Cell {
    row: int            # 0-9
    col: int            # 0-9
    has_ship: bool      # True if occupied by a ship
    ship_name: Optional[str]  # which ship occupies this cell
    is_shot: bool       # True if this cell has been targeted
    is_hit: bool        # True if shot and has_ship
}
```

#### Player
```python
Player {
    id: str             # "player1" or "player2"
    name: str           # Display name (e.g., "GPT-4o")
    model: str          # "openai/gpt-4o", "anthropic/claude-3-opus"
    board: List[List[Cell]]  # 10x10 grid
    ships: List[Ship]   # 5 ships
    shots_fired: List[Shot]  # history of shots taken
}
```

#### Shot
```python
Shot {
    row: int
    col: int
    result: "hit" | "miss" | "sunk"
    ship_name: Optional[str]  # if hit or sunk
    timestamp: datetime
}
```

#### GameState
```python
GameState {
    game_id: str
    status: "waiting" | "in_progress" | "finished"
    player1: Player
    player2: Player
    current_player: str   # "player1" or "player2"
    winner: Optional[str]
    turn_count: int
    created_at: datetime
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
}
```

### Hidden Board View (CRITICAL)

The `HiddenBoardView` is what each LLM receives. It contains:
1. **Own board**: Full visibility including ship positions + where opponent has shot
2. **Opponent board**: Only shows results of own shots (hits/misses), NEVER ship positions
3. **Summary stats**: Ships remaining, accuracy, shot count

```python
HiddenBoardView {
    own_board_ascii: str      # 10x10 grid with ships visible
    opponent_board_ascii: str # 10x10 grid with only shot results
    own_ships_remaining: List[str]
    opponent_ships_remaining: int  # count only, not names/positions
    shot_stats: {
        fired: int,
        hits: int,
        accuracy: float
    }
}
```

### WebSocket Event Payloads

#### GameStarted
```json
{
    "type": "game_started",
    "game_id": "abc123",
    "player1": {"id": "player1", "name": "GPT-4o"},
    "player2": {"id": "player2", "name": "Claude-3"},
    "first_player": "player1"
}
```

#### MoveMade
```json
{
    "type": "move_made",
    "player": "player1",
    "row": 3,
    "col": 5,
    "result": "hit",
    "ship_name": "Cruiser",
    "ship_sunk": false,
    "next_player": "player2",
    "turn_number": 7
}
```

#### ChatMessage
```json
{
    "type": "chat_message",
    "player": "player1",
    "message": "Targeting sector Delta-6. Fire!",
    "timestamp": "2024-01-15T10:30:00Z"
}
```

#### MetricsUpdate
```json
{
    "type": "metrics_update",
    "player1": {
        "shots_fired": 15,
        "hits": 7,
        "misses": 8,
        "accuracy": 46.67,
        "ships_remaining": 4,
        "ships_lost": 1,
        "avg_response_time_ms": 1250,
        "win_probability": 55.2
    },
    "player2": { ... }
}
```

#### GameOver
```json
{
    "type": "game_over",
    "winner": "player1",
    "winner_name": "GPT-4o",
    "total_turns": 47,
    "final_metrics": { ... },
    "reason": "All opponent ships destroyed"
}
```

## Game Loop Architecture

The game runs as an async background task triggered by `POST /api/game/{game_id}/start`:

```
┌────────────────────────────────────────────────────────────────┐
│                      GAME LOOP (async task)                     │
├────────────────────────────────────────────────────────────────┤
│  1. Get current player                                          │
│  2. Build HiddenBoardView for that player                       │
│  3. Call LLM API with hidden view + shot history               │
│  4. Parse LLM response (row, col, chat_message)                │
│  5. Validate move (in bounds, not already shot)                │
│  6. Apply move to game state                                    │
│  7. Check for sunk ships                                        │
│  8. Broadcast: move_made, chat_message, metrics_update         │
│  9. Check win condition                                         │
│ 10. If game over: broadcast game_over, exit                    │
│ 11. Switch to other player                                      │
│ 12. Add delay (configurable, ~1-2s for viewing)                │
│ 13. Repeat from step 1                                          │
└────────────────────────────────────────────────────────────────┘
```

## LLM Integration

### Prompt Template

```
You are playing Battleship as a naval commander. Make your next move.

YOUR BOARD (10x10):
  A B C D E F G H I J
0 . . S S S S S . . .
1 . . . . . . . . . .
2 B . . . . . . . . H
...
Legend: S=your ship, H=opponent hit your ship, M=opponent missed, .=water

OPPONENT BOARD (your shots):
  A B C D E F G H I J
0 . . H . M . . . . .
1 . . . . . . . . . .
...
Legend: H=your hit, M=your miss, .=not shot yet

Your ships remaining: Carrier(5), Battleship(4), Submarine(3)
Opponent ships remaining: 3 ships

Your stats: 12 shots fired, 5 hits (41.7% accuracy)

Respond with ONLY a JSON object:
{"row": 0-9, "col": 0-9, "message": "brief tactical message"}
```

### Move Validation & Retry

1. Parse JSON from LLM response
2. Validate `row` and `col` are integers 0-9
3. Check cell hasn't already been shot
4. If invalid: retry up to 3 times with error feedback
5. If all retries fail: pick random valid cell

### Provider Abstraction

```python
class LLMPlayer(ABC):
    @abstractmethod
    async def make_move(self, hidden_view: HiddenBoardView, 
                        shot_history: List[Shot],
                        chat_history: List[ChatMessage]) -> MoveResponse
```

Implementations:
- `OpenAIPlayer`: Uses `openai.AsyncOpenAI` with `gpt-4o`, `gpt-4-turbo`, etc.
- `AnthropicPlayer`: Uses `anthropic.AsyncAnthropic` with Claude models

## Metrics Calculation

### Per-Player Metrics
- `shots_fired`: Count of all shots
- `hits`: Count of shots that hit ships
- `misses`: Count of shots that missed
- `accuracy`: `hits / shots_fired * 100`
- `ships_remaining`: Count of player's ships not yet sunk
- `ships_sunk`: Count of opponent's ships this player has sunk
- `avg_response_time_ms`: Average LLM API call duration

### Win Probability Heuristic

```python
def win_probability(player, opponent):
    # Based on ship cells remaining
    player_health = sum(ship.size - len(ship.hits) for ship in player.ships)
    opponent_health = sum(ship.size - len(ship.hits) for ship in opponent.ships)
    total = player_health + opponent_health
    if total == 0:
        return 50.0
    # Weighted by remaining health
    return (opponent_health / total) * 100  # Higher opponent damage = higher win prob
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Serve frontend index.html |
| GET | `/static/*` | Serve frontend assets |
| POST | `/api/game/new` | Create new game with player models |
| GET | `/api/game/{game_id}` | Get current game state |
| POST | `/api/game/{game_id}/start` | Start the game loop |
| WS | `/ws/{game_id}` | WebSocket for real-time events |

### POST /api/game/new

Request:
```json
{
    "player1_model": "openai/gpt-4o",
    "player2_model": "anthropic/claude-3-5-sonnet-20241022",
    "player1_name": "GPT-4o",
    "player2_name": "Claude-3.5-Sonnet"
}
```

Response:
```json
{
    "game_id": "abc123",
    "status": "waiting"
}
```

## Frontend Architecture

### Components
1. **Game Boards**: Two 10x10 grids side by side
2. **Metrics Panel**: Live stats for both players
3. **Chat Feed**: Scrolling LLM messages with timestamps
4. **Control Panel**: New Game button, status indicator

### Animation System
- **Missile Launch**: CSS animation arcing from edge to target cell
- **Explosion**: Particle effect on hit (CSS keyframes + JS particles)
- **Water Splash**: Smaller animation on miss
- **Ship Sink**: Fade + rotate effect when ship is sunk

### Color Scheme (Dark Naval Theme)
- Background: `#0a1628` (deep navy)
- Grid cells: `#1a2d4a` (dark blue)
- Ship cells: `#2d5a3d` (military green)
- Hit markers: `#e74c3c` (red) with glow
- Miss markers: `#3498db` (blue) with ripple
- Text: `#94a3b8` (slate gray)
- Accents: `#22d3ee` (cyan glow)

## Security Considerations

1. **Hidden Board Integrity**: The `HiddenBoardView` class is the ONLY way to get board data for LLM prompts. Direct board access is encapsulated.

2. **API Keys**: Stored in `.env`, never in code or logs

3. **Input Validation**: All LLM moves validated before application

4. **Rate Limiting**: Consider adding for production (not in MVP)

## Configuration

All via environment variables:
- `OPENAI_API_KEY`: OpenAI API key
- `ANTHROPIC_API_KEY`: Anthropic API key
- `DEFAULT_OPENAI_MODEL`: Default OpenAI model (gpt-4o)
- `DEFAULT_ANTHROPIC_MODEL`: Default Anthropic model
- `TURN_DELAY_MS`: Delay between turns for viewing (1500)
- `LLM_TIMEOUT_SECONDS`: API call timeout (30)
- `MAX_MOVE_RETRIES`: Retries for invalid moves (3)

## File Structure

```
LLMFighter/
├── architecture.md          # This file
├── requirements.txt         # Python dependencies
├── .env.example            # Environment template
├── backend/
│   ├── __init__.py
│   ├── main.py             # FastAPI app, routes, WebSocket
│   ├── models.py           # Pydantic models
│   ├── game.py             # Game engine
│   ├── llm_client.py       # LLM abstraction
│   └── metrics.py          # Metrics tracking
└── frontend/
    ├── index.html          # Main HTML
    ├── style.css           # Dark naval theme
    └── app.js              # WebSocket client, rendering
```

## Future Considerations (Out of Scope for MVP)

- Database persistence (currently in-memory)
- User authentication
- Game replay/history
- Tournament mode
- Custom board sizes
- Spectator mode with chat
- Mobile responsive design
