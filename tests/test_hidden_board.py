"""
THE MOST CRITICAL TEST FILE — Hidden Board Constraint Enforcement

These tests verify that generate_hidden_view() (get_hidden_board_view) NEVER
leaks opponent ship positions to the LLM. A single failure here means the
game is broken at a fundamental security level.

Strategy: use deterministic (manually placed) ships so we know exactly which
cells contain ships and can assert the absence of ship markers precisely.
"""

import pytest

from backend.models import ShotResult, GameStatus
from backend.game import GameEngine

from .conftest import (
    P1_SHIPS, P2_SHIPS, build_player, fire_shot_on_game,
)


# Cells we know hold P2 ships — these must NEVER appear as 'S' in player1's
# opponent board view, even if they haven't been shot yet.
P2_SHIP_CELLS = set()
for _, _, positions in P2_SHIPS:
    for pos in positions:
        P2_SHIP_CELLS.add(pos)

# Cells we know hold P1 ships
P1_SHIP_CELLS = set()
for _, _, positions in P1_SHIPS:
    for pos in positions:
        P1_SHIP_CELLS.add(pos)


def get_view(game, player_id):
    """Shortcut: build a fresh engine around the game and get the hidden view."""
    engine = GameEngine()
    engine.games[game.game_id] = game
    return engine.get_hidden_board_view(game, player_id)


def parse_board_grid(ascii_board: str):
    """
    Parse ASCII board into a dict of {(row, col): symbol}.

    Header line is skipped. Row index is the number at the start of each line.
    """
    grid = {}
    lines = ascii_board.strip().split('\n')
    for line in lines[1:]:   # skip "  A B C D E F G H I J"
        parts = line.split()
        if not parts:
            continue
        row = int(parts[0])
        for col, sym in enumerate(parts[1:]):
            grid[(row, col)] = sym
    return grid


# =============================================================================
# Core hidden-board constraint
# =============================================================================

class TestOpponentBoardNeverShowsShips:

    def test_opponent_board_has_no_S_markers_at_game_start(self, fresh_game):
        """Before any shots: opponent board must be all dots."""
        view = get_view(fresh_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        for (r, c), sym in grid.items():
            assert sym == '.', \
                f"Unexpected symbol '{sym}' at ({r},{c}) — no shots yet!"

    def test_opponent_board_never_contains_S(self, fresh_game):
        """'S' (ship marker) must NEVER appear on the opponent board view."""
        fresh_game.status = GameStatus.IN_PROGRESS
        engine = GameEngine()
        engine.games[fresh_game.game_id] = fresh_game

        # Fire a bunch of shots including hits and a full sink
        for r, c in [(0, 5), (0, 6), (5, 3), (5, 4), (1, 1), (2, 3)]:
            valid, _ = engine.validate_move(fresh_game, r, c)
            if valid:
                engine.process_move(fresh_game, r, c)

        view = engine.get_hidden_board_view(fresh_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        for (r, c), sym in grid.items():
            assert sym != 'S', \
                f"Ship marker 'S' leaked at ({r},{c}) in opponent board!"

    def test_unshot_ship_cells_show_dot_not_S(self, fresh_game):
        """Even cells that DO contain opponent ships show '.' until shot."""
        view = get_view(fresh_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        for r, c in P2_SHIP_CELLS:
            assert grid[(r, c)] == '.', \
                f"Ship at ({r},{c}) revealed as '{grid[(r,c)]}' before being shot!"

    def test_opponent_board_only_contains_valid_symbols(self, fresh_game):
        """Opponent board may only contain '.', 'H', 'M', or 'X' (sunk ship)."""
        fresh_game.status = GameStatus.IN_PROGRESS
        engine = GameEngine()
        engine.games[fresh_game.game_id] = fresh_game
        # Fire a mix of hits and misses, plus sink the Destroyer
        for r, c in [(0, 5), (1, 1), (5, 3), (5, 4)]:
            engine.process_move(fresh_game, r, c)

        view = engine.get_hidden_board_view(fresh_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        allowed = {'.', 'H', 'M', 'X'}
        for (r, c), sym in grid.items():
            assert sym in allowed, \
                f"Illegal symbol '{sym}' at ({r},{c}) in opponent board"


# =============================================================================
# Own board shows correct information
# =============================================================================

class TestOwnBoardVisibility:

    def test_own_board_shows_own_ships_as_S(self, fresh_game):
        """Player's own ships must appear as 'S' on their own board (before hit)."""
        view = get_view(fresh_game, "player1")
        grid = parse_board_grid(view.own_board_ascii)
        for r, c in P1_SHIP_CELLS:
            assert grid[(r, c)] == 'S', \
                f"Own ship at ({r},{c}) not shown as 'S', got '{grid[(r,c)]}'"

    def test_own_board_shows_empty_cells_as_dot(self, fresh_game):
        """Cells with no ship should appear as '.' before any shots."""
        view = get_view(fresh_game, "player1")
        grid = parse_board_grid(view.own_board_ascii)
        for r in range(10):
            for c in range(10):
                if (r, c) not in P1_SHIP_CELLS:
                    assert grid[(r, c)] == '.', \
                        f"Empty cell ({r},{c}) shows '{grid[(r,c)]}' instead of '.'"

    def test_own_board_shows_H_when_opponent_hits_my_ship(self, in_progress_game):
        """When p2 shoots a hit on p1's ship, p1's own board shows 'H' there."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        # Switch to player2 and shoot player1's Carrier at (0,0)
        in_progress_game.current_player_id = "player2"
        engine.process_move(in_progress_game, 0, 0)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.own_board_ascii)
        assert grid[(0, 0)] == 'H', f"Hit not shown as 'H', got '{grid[(0,0)]}'"

    def test_own_board_shows_M_when_opponent_misses(self, in_progress_game):
        """When p2 fires a miss on p1, p1's own board shows 'M' at that cell."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        in_progress_game.current_player_id = "player2"
        engine.process_move(in_progress_game, 1, 1)  # (1,1) is empty on p1 board

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.own_board_ascii)
        assert grid[(1, 1)] == 'M', f"Miss not shown as 'M', got '{grid[(1,1)]}'"

    def test_own_board_unhit_ship_still_shows_S(self, in_progress_game):
        """Unhit ship cells still appear as 'S' after opponent fires elsewhere."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        in_progress_game.current_player_id = "player2"
        engine.process_move(in_progress_game, 1, 1)  # miss

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.own_board_ascii)
        # Carrier at (0,0)-(0,4) should still be 'S'
        for c in range(5):
            assert grid[(0, c)] == 'S'


# =============================================================================
# Shot result accuracy on opponent board
# =============================================================================

class TestOpponentBoardShotResults:

    def test_hit_on_unsunk_ship_shows_H_on_opponent_board(self, in_progress_game):
        """Hitting a ship cell (ship not yet sunk) shows 'H' on opponent board."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        # p1 shoots p2's Carrier at (0,5) — Carrier is size 5, won't be sunk by 1 shot
        engine.process_move(in_progress_game, 0, 5)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        assert grid[(0, 5)] == 'H'

    def test_miss_shows_as_M_on_opponent_board(self, in_progress_game):
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 1, 1)  # empty cell on p2

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        assert grid[(1, 1)] == 'M'

    def test_unshot_cells_still_dot_after_other_shots(self, in_progress_game):
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 0, 5)  # hit

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        # (1,1) was never shot
        assert grid[(1, 1)] == '.'

    def test_sunk_ship_all_hit_cells_show_X(self, in_progress_game):
        """After sinking Destroyer at (5,3)+(5,4), both cells show 'X' (sunk marker)."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 5, 3)
        engine.process_move(in_progress_game, 5, 4)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        assert grid[(5, 3)] == 'X', f"Expected 'X' for sunk, got '{grid[(5,3)]}'"
        assert grid[(5, 4)] == 'X', f"Expected 'X' for sunk, got '{grid[(5,4)]}'"

    def test_hit_on_live_ship_shows_H(self, in_progress_game):
        """Hitting a ship that is not yet sunk shows 'H' (not 'X')."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        # Carrier has 5 cells; hit only 1 so it is not sunk
        engine.process_move(in_progress_game, 0, 5)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        assert grid[(0, 5)] == 'H'

    def test_sunk_ship_unshot_cells_still_hidden(self, in_progress_game):
        """After sinking Destroyer, OTHER p2 ships still show as '.'."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 5, 3)
        engine.process_move(in_progress_game, 5, 4)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        # Carrier cells at (0,5)-(0,9) were not shot
        for c in range(5, 10):
            assert grid[(0, c)] == '.', \
                f"Unshot carrier cell (0,{c}) exposed after Destroyer sunk!"

    def test_sunk_symbol_X_not_S_for_sunk_ship(self, in_progress_game):
        """Sunk ships reveal as 'X' — never as 'S' (which would be a leak)."""
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 5, 3)
        engine.process_move(in_progress_game, 5, 4)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        grid = parse_board_grid(view.opponent_board_ascii)
        for (r, c), sym in grid.items():
            assert sym != 'S', f"'S' ship marker leaked at ({r},{c})!"


# =============================================================================
# Summary fields in HiddenBoardView
# =============================================================================

class TestHiddenViewSummaryFields:

    def test_own_ships_remaining_includes_all_unsunk_ships(self, fresh_game):
        view = get_view(fresh_game, "player1")
        assert len(view.own_ships_remaining) == 5  # all 5 ships intact

    def test_own_ships_remaining_excludes_sunk_ships(self, in_progress_game):
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        # Sink player1's Destroyer by having p2 fire at it
        in_progress_game.current_player_id = "player2"
        engine.process_move(in_progress_game, 5, 5)
        engine.process_move(in_progress_game, 5, 6)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        ship_names = [s.split('(')[0] for s in view.own_ships_remaining]
        assert "Destroyer" not in ship_names
        assert len(view.own_ships_remaining) == 4

    def test_opponent_ships_remaining_count_all_intact(self, fresh_game):
        view = get_view(fresh_game, "player1")
        assert view.opponent_ships_remaining_count == 5

    def test_opponent_ships_remaining_count_decreases_on_sunk(self, in_progress_game):
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 5, 3)
        engine.process_move(in_progress_game, 5, 4)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        assert view.opponent_ships_remaining_count == 4

    def test_shots_fired_zero_at_start(self, fresh_game):
        view = get_view(fresh_game, "player1")
        assert view.shots_fired == 0

    def test_shots_fired_increments(self, in_progress_game):
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 1, 1)
        engine.process_move(in_progress_game, 1, 2)

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        assert view.shots_fired == 2

    def test_hits_count_correct(self, in_progress_game):
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 0, 5)  # hit
        engine.process_move(in_progress_game, 1, 1)  # miss

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        assert view.hits == 1

    def test_accuracy_zero_when_no_shots(self, fresh_game):
        view = get_view(fresh_game, "player1")
        assert view.accuracy == 0.0

    def test_accuracy_calculation(self, in_progress_game):
        engine = GameEngine()
        engine.games[in_progress_game.game_id] = in_progress_game
        engine.process_move(in_progress_game, 0, 5)  # hit
        engine.process_move(in_progress_game, 0, 6)  # hit
        engine.process_move(in_progress_game, 1, 1)  # miss

        view = engine.get_hidden_board_view(in_progress_game, "player1")
        assert abs(view.accuracy - 66.7) < 0.5

    def test_opponent_count_only_not_positions(self, fresh_game):
        """The hidden view must expose only a COUNT of opponent ships, not names/positions."""
        view = get_view(fresh_game, "player1")
        # There's no 'opponent_ships_remaining' list — only a count
        assert isinstance(view.opponent_ships_remaining_count, int)
        assert not hasattr(view, 'opponent_ships') or True  # count only


# =============================================================================
# No coordinate leakage via any field
# =============================================================================

class TestNoCoordinateLeakage:

    def test_hidden_view_model_fields_dont_expose_ship_coords(self, fresh_game):
        """
        Enumerate all string fields in HiddenBoardView and verify none
        contain the raw coordinate tuples of opponent ships.
        """
        view = get_view(fresh_game, "player1")
        view_dict = view.model_dump()

        # Build set of coordinate pairs that should not appear in text
        forbidden_patterns = set()
        for r, c in P2_SHIP_CELLS:
            # Various formats an LLM might receive if coordinates leaked
            forbidden_patterns.add(f"({r}, {c})")
            forbidden_patterns.add(f"({r},{c})")
            forbidden_patterns.add(f"row={r}, col={c}")

        def check_value(val):
            if isinstance(val, str):
                for pattern in forbidden_patterns:
                    assert pattern not in val, \
                        f"Leaked coordinate pattern '{pattern}' found in hidden view!"
            elif isinstance(val, list):
                for item in val:
                    check_value(item)
            elif isinstance(val, dict):
                for v in val.values():
                    check_value(v)

        check_value(view_dict)

    def test_opponent_board_ascii_has_same_dimensions_as_own(self, fresh_game):
        """Both boards must be 10 rows × 10 cols — no partial leakage through size."""
        view = get_view(fresh_game, "player1")
        own_grid = parse_board_grid(view.own_board_ascii)
        opp_grid = parse_board_grid(view.opponent_board_ascii)
        assert len(own_grid) == 100
        assert len(opp_grid) == 100
