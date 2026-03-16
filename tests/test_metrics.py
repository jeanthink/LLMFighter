"""
Tests for MetricsTracker (metrics.py).

Covers:
- Accuracy calculation at 0, partial, and full shots
- Response time averaging
- Win probability bounds and relative ordering
- Metrics dict serialization
"""

import pytest

from backend.models import (
    GameStatus, ShotResult, Shot, Player, Board, Ship, GameState,
)
from backend.metrics import MetricsTracker

from .conftest import (
    P1_SHIPS, P2_SHIPS, build_player, fire_shot_on_game,
)
from backend.game import GameEngine


# =============================================================================
# Helpers
# =============================================================================

def make_tracker() -> MetricsTracker:
    return MetricsTracker()


def _add_shots(player: Player, hits: int, misses: int):
    """Inject synthetic shot records directly into a player."""
    for i in range(hits):
        player.shots_fired.append(Shot(row=i, col=0, result=ShotResult.HIT))
    for i in range(misses):
        player.shots_fired.append(Shot(row=i, col=1, result=ShotResult.MISS))


def fresh_pair():
    """Return (player1, player2) with standard fleets, no shots."""
    p1 = build_player("player1", "TestP1", P1_SHIPS)
    p2 = build_player("player2", "TestP2", P2_SHIPS)
    return p1, p2


# =============================================================================
# Accuracy
# =============================================================================

class TestAccuracy:

    def test_accuracy_zero_with_no_shots(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.accuracy == 0.0

    def test_accuracy_100_percent_all_hits(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        _add_shots(p1, hits=5, misses=0)
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.accuracy == 100.0

    def test_accuracy_0_percent_all_misses(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        _add_shots(p1, hits=0, misses=10)
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.accuracy == 0.0

    def test_accuracy_50_percent(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        _add_shots(p1, hits=5, misses=5)
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert abs(metrics.accuracy - 50.0) < 0.1

    def test_accuracy_with_N_hits_K_shots(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        hits, total = 3, 7
        _add_shots(p1, hits=hits, misses=total - hits)
        metrics = tracker.calculate_player_metrics(p1, p2)
        expected = hits / total * 100
        assert abs(metrics.accuracy - expected) < 0.2

    def test_shots_fired_count(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        _add_shots(p1, hits=3, misses=4)
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.shots_fired == 7

    def test_hits_count(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        _add_shots(p1, hits=4, misses=2)
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.hits == 4

    def test_misses_count(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        _add_shots(p1, hits=4, misses=3)
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.misses == 3

    def test_sunk_result_counted_as_hit(self):
        """A SUNK shot must be counted as a hit for accuracy purposes."""
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        p1.shots_fired.append(Shot(row=0, col=0, result=ShotResult.SUNK))
        p1.shots_fired.append(Shot(row=1, col=0, result=ShotResult.MISS))
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.hits == 1
        assert metrics.accuracy == 50.0


# =============================================================================
# Ships remaining / lost / sunk
# =============================================================================

class TestShipCounts:

    def test_ships_remaining_all_intact(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.ships_remaining == 5

    def test_ships_lost_zero_when_all_intact(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.ships_lost == 0

    def test_ships_sunk_opponent_zero_at_start(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.ships_sunk == 0

    def test_ships_remaining_decreases_on_sunk(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        # Manually sink p1's Destroyer (size 2)
        destroyer = next(s for s in p1.ships if s.name == "Destroyer")
        for r, c in destroyer.positions:
            destroyer.register_hit(r, c)

        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.ships_remaining == 4
        assert metrics.ships_lost == 1

    def test_ships_sunk_increases_when_opponent_ship_sunk(self):
        """ships_sunk reflects opponent ships this player has sunk."""
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        # Sink p2's Destroyer
        destroyer = next(s for s in p2.ships if s.name == "Destroyer")
        for r, c in destroyer.positions:
            destroyer.register_hit(r, c)

        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.ships_sunk == 1


# =============================================================================
# Response time
# =============================================================================

class TestResponseTime:

    def test_avg_response_time_zero_when_no_responses(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.avg_response_time_ms == 0.0

    def test_avg_response_time_single_value(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        p1.response_times_ms = [1200]
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.avg_response_time_ms == 1200.0

    def test_avg_response_time_multiple_values(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        p1.response_times_ms = [1000, 2000, 3000]
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert abs(metrics.avg_response_time_ms - 2000.0) < 1.0

    def test_avg_response_time_averaged_correctly(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        times = [500, 750, 1000, 1250]
        p1.response_times_ms = times
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert abs(metrics.avg_response_time_ms - sum(times) / len(times)) < 1.0


# =============================================================================
# Win probability
# =============================================================================

class TestWinProbability:

    def test_win_probability_in_valid_range(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        assert 0.0 <= metrics.win_probability <= 100.0

    def test_win_probability_clamped_to_5_95(self):
        """Even in extreme situations, probability stays in [5, 95]."""
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        # Devastate p2 — sink all but one ship
        for _, _, positions in P2_SHIPS[:-1]:
            ship_name = _[0] if isinstance(_, str) else None
            pass
        # Easier: sink 4 of 5 p2 ships
        for ship in list(p2.ships)[:-1]:
            for r, c in ship.positions:
                ship.register_hit(r, c)

        metrics = tracker.calculate_player_metrics(p1, p2)
        assert metrics.win_probability <= 95.0

    def test_equal_health_near_50_percent(self):
        """When both sides are untouched, probability should be near 50%."""
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        # The formula gives exactly 50% for equal health
        assert abs(metrics.win_probability - 50.0) < 1.0

    def test_more_opponent_damage_increases_win_prob(self):
        """Damaging more opponent ships raises win probability."""
        tracker = make_tracker()
        p1_undamaged, p2_fresh = fresh_pair()
        p1_winning, p2_damaged = fresh_pair()

        # Sink two of p2_damaged's ships
        for ship in list(p2_damaged.ships)[:2]:
            for r, c in ship.positions:
                ship.register_hit(r, c)

        m_even = tracker.calculate_player_metrics(p1_undamaged, p2_fresh)
        m_winning = tracker.calculate_player_metrics(p1_winning, p2_damaged)
        assert m_winning.win_probability > m_even.win_probability

    def test_player_with_more_self_damage_has_lower_win_prob(self):
        """When player's own ships are damaged, win probability drops."""
        tracker = make_tracker()
        p1_healthy, p2 = fresh_pair()
        p1_damaged, p2_copy = fresh_pair()

        # Damage three of p1_damaged's ships
        for ship in list(p1_damaged.ships)[:3]:
            for r, c in ship.positions[:ship.size // 2]:
                ship.register_hit(r, c)

        m_healthy = tracker.calculate_player_metrics(p1_healthy, p2)
        m_damaged = tracker.calculate_player_metrics(p1_damaged, p2_copy)
        assert m_damaged.win_probability < m_healthy.win_probability


# =============================================================================
# Serialization
# =============================================================================

class TestMetricsSerialization:

    def test_player_metrics_serialize_to_dict(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        metrics = tracker.calculate_player_metrics(p1, p2)
        d = metrics.model_dump()
        assert isinstance(d, dict)
        assert "shots_fired" in d
        assert "accuracy" in d
        assert "win_probability" in d

    def test_metrics_update_event_serializes(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        game = GameState(
            player1=p1,
            player2=p2,
            current_player_id="player1",
            status=GameStatus.WAITING,
        )
        update = tracker.get_metrics_update(game)
        d = update.model_dump()
        assert "player1" in d
        assert "player2" in d

    def test_get_metrics_dict_returns_dict(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        game = GameState(
            player1=p1,
            player2=p2,
            current_player_id="player1",
            status=GameStatus.WAITING,
        )
        d = tracker.get_metrics_dict(game)
        assert isinstance(d, dict)

    def test_metrics_dict_no_exception_with_various_states(self):
        """Serialization must not raise regardless of game state."""
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        _add_shots(p1, hits=3, misses=5)
        p1.response_times_ms = [800, 1200]
        game = GameState(
            player1=p1,
            player2=p2,
            current_player_id="player1",
            status=GameStatus.IN_PROGRESS,
        )
        result = tracker.get_metrics_dict(game)
        assert result is not None

    def test_all_expected_keys_present(self):
        tracker = make_tracker()
        p1, p2 = fresh_pair()
        game = GameState(
            player1=p1,
            player2=p2,
            current_player_id="player1",
            status=GameStatus.WAITING,
        )
        update = tracker.get_metrics_update(game)
        p_dict = update.player1.model_dump()
        expected_keys = {
            "shots_fired", "hits", "misses", "accuracy",
            "ships_remaining", "ships_lost", "ships_sunk",
            "avg_response_time_ms", "win_probability",
        }
        assert expected_keys.issubset(p_dict.keys())
