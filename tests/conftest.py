"""
Shared fixtures and helpers for LLMFighter test suite.

All fixtures use manually placed ships so tests are fully deterministic —
no random placement, no guessing where ships land.
"""

import pytest
from datetime import datetime
from typing import List, Tuple

from backend.models import (
    GameState, Player, Ship, Board, Shot, ShotResult, GameStatus,
)
from backend.game import GameEngine


# =============================================================================
# Deterministic fleet layouts — positions are hand-picked to avoid overlaps
# =============================================================================

# Player 1 fleet
P1_SHIPS: List[Tuple[str, int, List[Tuple[int, int]]]] = [
    ("Carrier",    5, [(0, 0), (0, 1), (0, 2), (0, 3), (0, 4)]),   # row 0, cols 0-4
    ("Battleship", 4, [(2, 0), (3, 0), (4, 0), (5, 0)]),            # col 0, rows 2-5
    ("Cruiser",    3, [(7, 5), (7, 6), (7, 7)]),                     # row 7, cols 5-7
    ("Submarine",  3, [(9, 0), (9, 1), (9, 2)]),                     # row 9, cols 0-2
    ("Destroyer",  2, [(5, 5), (5, 6)]),                             # row 5, cols 5-6
]

# Player 2 fleet — entirely different cells
P2_SHIPS: List[Tuple[str, int, List[Tuple[int, int]]]] = [
    ("Carrier",    5, [(0, 5), (0, 6), (0, 7), (0, 8), (0, 9)]),   # row 0, cols 5-9
    ("Battleship", 4, [(2, 9), (3, 9), (4, 9), (5, 9)]),            # col 9, rows 2-5
    ("Cruiser",    3, [(7, 2), (7, 3), (7, 4)]),                     # row 7, cols 2-4
    ("Submarine",  3, [(9, 7), (9, 8), (9, 9)]),                     # row 9, cols 7-9
    ("Destroyer",  2, [(5, 3), (5, 4)]),                             # row 5, cols 3-4
]


def build_player(player_id: str, name: str,
                 ship_configs: List[Tuple[str, int, List[Tuple[int, int]]]]) -> Player:
    """Create a Player with ships placed at known, manually specified positions."""
    player = Player(
        id=player_id,
        name=name,
        model=f"test/{player_id}",
        board=Board.create_empty(),
        ships=[],
    )
    for ship_name, ship_size, positions in ship_configs:
        ship = Ship(name=ship_name, size=ship_size, positions=positions)
        player.ships.append(ship)
        for r, c in positions:
            player.board.cells[r][c].has_ship = True
            player.board.cells[r][c].ship_name = ship_name
    return player


def fire_shot_on_game(game: GameState, engine: GameEngine,
                      row: int, col: int) -> Tuple[ShotResult, any, bool]:
    """Helper: validate and process a single shot. Raises on invalid move."""
    valid, err = engine.validate_move(game, row, col)
    assert valid, f"Test setup shot ({row},{col}) rejected: {err}"
    result, ship_name, sunk = engine.process_move(game, row, col)
    return result, ship_name, sunk


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def fresh_engine() -> GameEngine:
    """A brand-new GameEngine instance with no games registered."""
    return GameEngine()


@pytest.fixture
def player1_with_ships() -> Player:
    """Player 1 with deterministically placed fleet."""
    return build_player("player1", "TestPlayer1", P1_SHIPS)


@pytest.fixture
def player2_with_ships() -> Player:
    """Player 2 with deterministically placed fleet."""
    return build_player("player2", "TestPlayer2", P2_SHIPS)


@pytest.fixture
def fresh_game(player1_with_ships, player2_with_ships) -> GameState:
    """GameState in WAITING status with known ship positions."""
    return GameState(
        player1=player1_with_ships,
        player2=player2_with_ships,
        current_player_id="player1",
        status=GameStatus.WAITING,
    )


@pytest.fixture
def in_progress_game(fresh_game) -> GameState:
    """GameState already in IN_PROGRESS status."""
    fresh_game.status = GameStatus.IN_PROGRESS
    fresh_game.started_at = datetime.utcnow()
    return fresh_game


@pytest.fixture
def engine_with_game(fresh_engine, fresh_game):
    """Returns (engine, game) where the game is registered in the engine."""
    fresh_engine.games[fresh_game.game_id] = fresh_game
    return fresh_engine, fresh_game


def advance_game(game: GameState, engine: GameEngine, n_shots: int) -> GameState:
    """
    Fire n_shots alternating between player1 and player2, targeting cells
    that are guaranteed to be empty (rows 3-6, cols 5-8 are clear for both
    test fleets).  Used by callers that need a game at a specific turn count.
    """
    # Pre-computed safe cells that don't overlap either fleet
    safe_cells = [(r, c) for r in range(3, 7) for c in range(6, 9)]
    game.status = GameStatus.IN_PROGRESS

    for i in range(n_shots):
        row, col = safe_cells[i % len(safe_cells)]
        if i % 2 == 1:
            col += 1  # slight offset so p2 targets a distinct cell
        row_to_use = (row + i // len(safe_cells)) % 10
        col_to_use = col % 10
        # Fall back to iterating if needed
        valid, _ = engine.validate_move(game, row_to_use, col_to_use)
        if not valid:
            for r in range(10):
                for c in range(10):
                    v, _ = engine.validate_move(game, r, c)
                    if v:
                        row_to_use, col_to_use = r, c
                        break
                else:
                    continue
                break
        engine.process_move(game, row_to_use, col_to_use)
        game.turn_count += 1
        game.switch_player()

    return game
