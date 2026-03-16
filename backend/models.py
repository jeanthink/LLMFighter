"""
LLMFighter - Pydantic Models

All data models for game state, WebSocket events, and LLM communication.
CRITICAL: HiddenBoardView enforces the hidden board constraint.
"""

from datetime import datetime
from enum import Enum
from typing import Optional, List, Tuple, Set
from pydantic import BaseModel, Field
import uuid


class ShotResult(str, Enum):
    HIT = "hit"
    MISS = "miss"
    SUNK = "sunk"


class GameStatus(str, Enum):
    WAITING = "waiting"
    IN_PROGRESS = "in_progress"
    FINISHED = "finished"


class CellState(str, Enum):
    EMPTY = "empty"
    SHIP = "ship"
    HIT = "hit"
    MISS = "miss"


# =============================================================================
# Core Game Models
# =============================================================================

class Ship(BaseModel):
    """A ship on the board."""
    name: str
    size: int
    positions: List[Tuple[int, int]] = Field(default_factory=list)
    hits: Set[Tuple[int, int]] = Field(default_factory=set)

    class Config:
        arbitrary_types_allowed = True

    @property
    def is_sunk(self) -> bool:
        return len(self.hits) >= self.size

    @property
    def remaining_health(self) -> int:
        return self.size - len(self.hits)

    def hit_at(self, row: int, col: int) -> bool:
        """Check if this ship occupies the given position."""
        return (row, col) in self.positions

    def register_hit(self, row: int, col: int) -> bool:
        """Register a hit at position. Returns True if ship is now sunk."""
        if (row, col) in self.positions:
            self.hits.add((row, col))
            return self.is_sunk
        return False

    def model_dump(self, **kwargs):
        data = super().model_dump(**kwargs)
        data['hits'] = list(self.hits)
        data['is_sunk'] = self.is_sunk
        return data


class Cell(BaseModel):
    """A single cell on the board."""
    row: int
    col: int
    has_ship: bool = False
    ship_name: Optional[str] = None
    is_shot: bool = False

    @property
    def is_hit(self) -> bool:
        return self.is_shot and self.has_ship

    @property
    def is_miss(self) -> bool:
        return self.is_shot and not self.has_ship


class Shot(BaseModel):
    """Record of a shot fired."""
    row: int
    col: int
    result: ShotResult
    ship_name: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class Board(BaseModel):
    """A 10x10 game board."""
    cells: List[List[Cell]] = Field(default_factory=list)

    @classmethod
    def create_empty(cls) -> "Board":
        cells = [
            [Cell(row=r, col=c) for c in range(10)]
            for r in range(10)
        ]
        return cls(cells=cells)

    def get_cell(self, row: int, col: int) -> Cell:
        return self.cells[row][col]

    def is_valid_position(self, row: int, col: int) -> bool:
        return 0 <= row < 10 and 0 <= col < 10


class Player(BaseModel):
    """A player in the game (represents an LLM)."""
    id: str
    name: str
    model: str  # e.g., "openai/gpt-4o" or "anthropic/claude-3-5-sonnet"
    board: Board = Field(default_factory=Board.create_empty)
    ships: List[Ship] = Field(default_factory=list)
    shots_fired: List[Shot] = Field(default_factory=list)
    response_times_ms: List[int] = Field(default_factory=list)

    @property
    def ships_remaining(self) -> List[Ship]:
        return [s for s in self.ships if not s.is_sunk]

    @property
    def all_ships_sunk(self) -> bool:
        return all(s.is_sunk for s in self.ships)

    def get_shot_at(self, row: int, col: int) -> Optional[Shot]:
        for shot in self.shots_fired:
            if shot.row == row and shot.col == col:
                return shot
        return None


class GameState(BaseModel):
    """Complete game state."""
    game_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    status: GameStatus = GameStatus.WAITING
    player1: Player
    player2: Player
    current_player_id: str = "player1"
    winner: Optional[str] = None
    turn_count: int = 0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    chat_history: List["ChatMessage"] = Field(default_factory=list)

    def get_current_player(self) -> Player:
        return self.player1 if self.current_player_id == "player1" else self.player2

    def get_opponent(self, player_id: str) -> Player:
        return self.player2 if player_id == "player1" else self.player1

    def switch_player(self):
        self.current_player_id = "player2" if self.current_player_id == "player1" else "player1"


# =============================================================================
# Hidden Board View - CRITICAL for LLM Security
# =============================================================================

class HiddenBoardView(BaseModel):
    """
    The view of the game that an LLM receives.
    
    CRITICAL: This is the ONLY way LLMs see board state.
    - own_board_ascii: Shows the player's ships and where opponent has shot
    - opponent_board_ascii: Shows ONLY the player's shot results, NEVER ship positions
    """
    own_board_ascii: str
    opponent_board_ascii: str
    own_ships_remaining: List[str]
    opponent_ships_remaining_count: int
    shots_fired: int
    hits: int
    accuracy: float


# =============================================================================
# WebSocket Event Models
# =============================================================================

class WSEventType(str, Enum):
    GAME_STARTED = "game_started"
    MOVE_MADE = "move_made"
    CHAT_MESSAGE = "chat_message"
    METRICS_UPDATE = "metrics_update"
    GAME_OVER = "game_over"
    ERROR = "error"


class PlayerInfo(BaseModel):
    """Minimal player info for events."""
    id: str
    name: str
    model: str


class GameStartedEvent(BaseModel):
    """Sent when game begins."""
    type: str = WSEventType.GAME_STARTED.value
    game_id: str
    player1: PlayerInfo
    player2: PlayerInfo
    first_player: str
    player1_ships: List[dict] = Field(default_factory=list)  # [{"name": "Carrier", "positions": [[r,c], ...]}, ...]
    player2_ships: List[dict] = Field(default_factory=list)


class MoveMadeEvent(BaseModel):
    """Sent after each move."""
    type: str = WSEventType.MOVE_MADE.value
    player: str
    player_name: str
    row: int
    col: int
    result: ShotResult
    ship_name: Optional[str] = None
    ship_sunk: bool = False
    ship_positions: Optional[List[List[int]]] = None  # [[row, col], ...] for sunk ship cells
    next_player: str
    turn_number: int


class ChatMessage(BaseModel):
    """LLM flavor chat message."""
    type: str = WSEventType.CHAT_MESSAGE.value
    player: str
    player_name: str
    message: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class PlayerMetrics(BaseModel):
    """Metrics for a single player."""
    shots_fired: int
    hits: int
    misses: int
    accuracy: float
    ships_remaining: int
    ships_lost: int
    ships_sunk: int  # opponent ships this player has sunk
    avg_response_time_ms: float
    win_probability: float


class MetricsUpdateEvent(BaseModel):
    """Periodic metrics broadcast."""
    type: str = WSEventType.METRICS_UPDATE.value
    player1: PlayerMetrics
    player2: PlayerMetrics


class GameOverEvent(BaseModel):
    """Sent when game ends."""
    type: str = WSEventType.GAME_OVER.value
    winner: str
    winner_name: str
    total_turns: int
    reason: str
    final_metrics: MetricsUpdateEvent


class ErrorEvent(BaseModel):
    """Error notification."""
    type: str = WSEventType.ERROR.value
    message: str
    details: Optional[str] = None


# =============================================================================
# API Request/Response Models
# =============================================================================

class NewGameRequest(BaseModel):
    """Request to create a new game."""
    player1_model: str = Field(default="openai/gpt-4o")
    player2_model: str = Field(default="anthropic/claude-3-5-sonnet-20241022")
    player1_name: str = Field(default="GPT-4o")
    player2_name: str = Field(default="Claude-3.5-Sonnet")


class NewGameResponse(BaseModel):
    """Response after creating a game."""
    game_id: str
    status: GameStatus


class GameStateResponse(BaseModel):
    """Public game state response (no hidden information)."""
    game_id: str
    status: GameStatus
    player1: PlayerInfo
    player2: PlayerInfo
    current_player: str
    turn_count: int
    winner: Optional[str] = None


# =============================================================================
# LLM Request/Response Models
# =============================================================================

class LLMMoveRequest(BaseModel):
    """Data sent to LLM for move decision."""
    hidden_view: HiddenBoardView
    shot_history: List[Shot]
    chat_history: List[ChatMessage]
    turn_number: int


class LLMMoveResponse(BaseModel):
    """Expected response from LLM."""
    row: int = Field(ge=0, le=9)
    col: int = Field(ge=0, le=9)
    message: str = Field(default="")


# Update forward references
GameState.model_rebuild()
