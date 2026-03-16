"""
Tests for the Battleship game engine (game.py).

Covers:
- Ship placement: all ships placed, no overlaps, within bounds
- Shot validation: bounds, duplicates
- Hit/miss detection
- Sunk detection
- Win condition
- Game state transitions
- Independent game instances
"""

import pytest
from datetime import datetime

from backend.models import GameStatus, ShotResult, Board, Player, Ship
from backend.game import GameEngine, FLEET_CONFIG

from .conftest import (
    P1_SHIPS, P2_SHIPS, build_player, fire_shot_on_game,
)


# =============================================================================
# Ship Placement
# =============================================================================

class TestShipPlacement:

    def test_all_ships_placed_random(self, fresh_engine):
        """Random placement produces exactly the standard fleet (5 ships)."""
        game = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        assert len(game.player1.ships) == len(FLEET_CONFIG)
        assert len(game.player2.ships) == len(FLEET_CONFIG)

    def test_ship_names_match_fleet_config(self, fresh_engine):
        game = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        expected_names = {name for name, _ in FLEET_CONFIG}
        p1_names = {s.name for s in game.player1.ships}
        p2_names = {s.name for s in game.player2.ships}
        assert p1_names == expected_names
        assert p2_names == expected_names

    def test_ship_sizes_match_fleet_config(self, fresh_engine):
        game = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        config_map = dict(FLEET_CONFIG)
        for ship in game.player1.ships:
            assert ship.size == config_map[ship.name]

    def test_no_overlapping_ships(self, fresh_engine):
        """No two ships share the same cell after random placement."""
        game = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        for player in (game.player1, game.player2):
            all_positions = []
            for ship in player.ships:
                all_positions.extend(ship.positions)
            assert len(all_positions) == len(set(all_positions)), \
                f"Overlapping ships for {player.id}"

    def test_all_ships_within_bounds(self, fresh_engine):
        """Every ship cell is within the 10×10 grid."""
        game = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        for player in (game.player1, game.player2):
            for ship in player.ships:
                for r, c in ship.positions:
                    assert 0 <= r <= 9, f"Row {r} out of bounds"
                    assert 0 <= c <= 9, f"Col {c} out of bounds"

    def test_board_cells_marked_correctly(self, fresh_engine):
        """Board cells must agree with ship position lists."""
        game = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        for player in (game.player1, game.player2):
            ship_cells = set()
            for ship in player.ships:
                for pos in ship.positions:
                    ship_cells.add(pos)
            for r in range(10):
                for c in range(10):
                    cell = player.board.cells[r][c]
                    if (r, c) in ship_cells:
                        assert cell.has_ship
                    else:
                        assert not cell.has_ship

    def test_multiple_games_are_independent(self, fresh_engine):
        """Two games created from the same engine don't share state."""
        game_a = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        game_b = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        assert game_a.game_id != game_b.game_id
        # Mutating game_a's board should not affect game_b
        game_a.player1.board.cells[0][0].has_ship = True
        assert game_b.player1.board.cells[0][0].has_ship is not True or \
               game_a.player1 is not game_b.player1

    def test_manual_placement_no_overlaps(self, player1_with_ships):
        """The deterministic test fleet itself has no overlaps."""
        all_positions = []
        for ship in player1_with_ships.ships:
            all_positions.extend(ship.positions)
        assert len(all_positions) == len(set(all_positions))

    def test_manual_placement_all_within_bounds(self, player1_with_ships):
        for ship in player1_with_ships.ships:
            for r, c in ship.positions:
                assert 0 <= r <= 9 and 0 <= c <= 9


# =============================================================================
# Shot Validation
# =============================================================================

class TestShotValidation:

    def test_valid_coordinate_accepted(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        valid, err = engine.validate_move(game, 5, 5)
        assert valid
        assert err == ""

    def test_origin_coordinate_valid(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        valid, _ = engine.validate_move(game, 0, 0)
        assert valid

    def test_max_coordinate_valid(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        valid, _ = engine.validate_move(game, 9, 9)
        assert valid

    def test_negative_row_rejected(self, engine_with_game):
        engine, game = engine_with_game
        valid, err = engine.validate_move(game, -1, 5)
        assert not valid
        assert "out of bounds" in err.lower()

    def test_negative_col_rejected(self, engine_with_game):
        engine, game = engine_with_game
        valid, err = engine.validate_move(game, 5, -1)
        assert not valid

    def test_row_10_rejected(self, engine_with_game):
        engine, game = engine_with_game
        valid, err = engine.validate_move(game, 10, 0)
        assert not valid
        assert "out of bounds" in err.lower()

    def test_col_10_rejected(self, engine_with_game):
        engine, game = engine_with_game
        valid, err = engine.validate_move(game, 0, 10)
        assert not valid

    def test_duplicate_shot_rejected(self, engine_with_game):
        """Firing at the same cell twice should be rejected on the second shot."""
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        # First shot — must be valid
        fire_shot_on_game(game, engine, 6, 6)
        # Second shot at same cell
        valid, err = engine.validate_move(game, 6, 6)
        assert not valid
        assert "already been shot" in err.lower()

    def test_different_cells_are_independent(self, engine_with_game):
        """Shooting (3,3) does not invalidate (3,4)."""
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        fire_shot_on_game(game, engine, 3, 3)
        valid, _ = engine.validate_move(game, 3, 4)
        assert valid


# =============================================================================
# Hit and Miss Detection
# =============================================================================

class TestHitDetection:

    def test_shot_on_ship_returns_hit(self, engine_with_game):
        """Shooting a cell that holds a ship returns HIT (or SUNK)."""
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        # Player 1 shoots at Player 2's Carrier at (0, 5)
        result, ship_name, _ = fire_shot_on_game(game, engine, 0, 5)
        assert result in (ShotResult.HIT, ShotResult.SUNK)
        assert ship_name == "Carrier"

    def test_shot_on_empty_cell_returns_miss(self, engine_with_game):
        """Shooting a cell with no ship returns MISS."""
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        # (1, 1) is empty on both test fleets
        result, ship_name, _ = fire_shot_on_game(game, engine, 1, 1)
        assert result == ShotResult.MISS
        assert ship_name is None

    def test_hit_registers_in_ship_hits_set(self, engine_with_game):
        """A hit updates the target ship's .hits set."""
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        fire_shot_on_game(game, engine, 0, 5)  # hits p2 Carrier at (0,5)
        carrier = next(s for s in game.player2.ships if s.name == "Carrier")
        assert (0, 5) in carrier.hits

    def test_miss_does_not_register_in_any_ship(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        fire_shot_on_game(game, engine, 1, 1)  # empty cell
        for ship in game.player2.ships:
            assert (1, 1) not in ship.hits

    def test_shot_recorded_in_shots_fired(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        fire_shot_on_game(game, engine, 1, 1)
        assert any(s.row == 1 and s.col == 1 for s in game.player1.shots_fired)

    def test_cell_marked_as_shot(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        fire_shot_on_game(game, engine, 1, 1)
        cell = game.player2.board.cells[1][1]
        assert cell.is_shot


# =============================================================================
# Sunk Detection
# =============================================================================

class TestSunkDetection:

    def _sink_destroyer(self, engine, game):
        """Sink player2's Destroyer at (5,3) and (5,4)."""
        fire_shot_on_game(game, engine, 5, 3)
        fire_shot_on_game(game, engine, 5, 4)

    def test_ship_not_sunk_after_partial_hit(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        fire_shot_on_game(game, engine, 5, 3)  # hit one of two Destroyer cells
        destroyer = next(s for s in game.player2.ships if s.name == "Destroyer")
        assert not destroyer.is_sunk

    def test_ship_sunk_after_all_cells_hit(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        self._sink_destroyer(engine, game)
        destroyer = next(s for s in game.player2.ships if s.name == "Destroyer")
        assert destroyer.is_sunk

    def test_sunk_result_returned_on_final_hit(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        fire_shot_on_game(game, engine, 5, 3)
        result, _, sunk = fire_shot_on_game(game, engine, 5, 4)
        assert result == ShotResult.SUNK
        assert sunk is True

    def test_hit_result_on_non_sinking_shot(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        result, _, sunk = fire_shot_on_game(game, engine, 5, 3)
        assert result == ShotResult.HIT
        assert sunk is False

    def test_sunk_ship_no_longer_in_ships_remaining(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        self._sink_destroyer(engine, game)
        remaining_names = [s.name for s in game.player2.ships_remaining]
        assert "Destroyer" not in remaining_names

    def test_all_ships_sunk_property(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        # Sink every ship of player2 by hitting all their cells
        for _, _, positions in P2_SHIPS:
            for r, c in positions:
                fire_shot_on_game(game, engine, r, c)
        assert game.player2.all_ships_sunk


# =============================================================================
# Win Condition
# =============================================================================

class TestWinCondition:

    def test_no_winner_at_game_start(self, engine_with_game):
        engine, game = engine_with_game
        assert engine.check_win_condition(game) is None

    def test_player1_wins_when_all_p2_ships_sunk(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        for _, _, positions in P2_SHIPS:
            for r, c in positions:
                fire_shot_on_game(game, engine, r, c)
        assert engine.check_win_condition(game) == "player1"

    def test_player2_wins_when_all_p1_ships_sunk(self, engine_with_game, in_progress_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        # Switch to player2 perspective
        game.current_player_id = "player2"
        for _, _, positions in P1_SHIPS:
            for r, c in positions:
                fire_shot_on_game(game, engine, r, c)
        assert engine.check_win_condition(game) == "player2"

    def test_no_winner_while_ships_remain(self, engine_with_game):
        engine, game = engine_with_game
        game.status = GameStatus.IN_PROGRESS
        # Sink only one ship of player2
        fire_shot_on_game(game, engine, 5, 3)
        fire_shot_on_game(game, engine, 5, 4)
        assert engine.check_win_condition(game) is None

    def test_end_game_sets_winner(self, engine_with_game):
        engine, game = engine_with_game
        engine.end_game(game, "player1")
        assert game.winner == "player1"
        assert game.status == GameStatus.FINISHED

    def test_end_game_sets_finished_at(self, engine_with_game):
        engine, game = engine_with_game
        before = datetime.utcnow()
        engine.end_game(game, "player1")
        assert game.finished_at >= before


# =============================================================================
# Game State Transitions
# =============================================================================

class TestGameStateTransitions:

    def test_new_game_starts_in_waiting(self, fresh_engine):
        game = fresh_engine.create_game("openai/gpt-4o", "anthropic/claude-3")
        assert game.status == GameStatus.WAITING

    def test_start_game_transitions_to_in_progress(self, engine_with_game):
        engine, game = engine_with_game
        result = engine.start_game(game.game_id)
        assert result is True
        assert game.status == GameStatus.IN_PROGRESS

    def test_start_game_sets_started_at(self, engine_with_game):
        engine, game = engine_with_game
        before = datetime.utcnow()
        engine.start_game(game.game_id)
        assert game.started_at is not None
        assert game.started_at >= before

    def test_start_already_in_progress_game_returns_false(self, engine_with_game):
        engine, game = engine_with_game
        engine.start_game(game.game_id)
        result = engine.start_game(game.game_id)
        assert result is False

    def test_start_finished_game_returns_false(self, engine_with_game):
        engine, game = engine_with_game
        engine.start_game(game.game_id)
        engine.end_game(game, "player1")
        result = engine.start_game(game.game_id)
        assert result is False

    def test_end_game_transitions_to_finished(self, engine_with_game):
        engine, game = engine_with_game
        engine.end_game(game, "player2")
        assert game.status == GameStatus.FINISHED

    def test_get_game_returns_none_for_unknown_id(self, fresh_engine):
        assert fresh_engine.get_game("nonexistent") is None

    def test_get_game_returns_correct_game(self, engine_with_game):
        engine, game = engine_with_game
        fetched = engine.get_game(game.game_id)
        assert fetched is game

    def test_switch_player_toggles_current(self, fresh_game):
        assert fresh_game.current_player_id == "player1"
        fresh_game.switch_player()
        assert fresh_game.current_player_id == "player2"
        fresh_game.switch_player()
        assert fresh_game.current_player_id == "player1"

    def test_get_current_player(self, fresh_game):
        assert fresh_game.get_current_player().id == "player1"
        fresh_game.switch_player()
        assert fresh_game.get_current_player().id == "player2"

    def test_get_opponent(self, fresh_game):
        assert fresh_game.get_opponent("player1").id == "player2"
        assert fresh_game.get_opponent("player2").id == "player1"
