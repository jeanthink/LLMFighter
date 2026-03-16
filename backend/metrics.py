"""
LLMFighter - Metrics Tracker

Tracks and calculates game metrics for both players:
- Shots fired, hits, misses, accuracy
- Ships remaining/lost/sunk
- Average response time
- Win probability
"""

from typing import Dict, Any
from .models import (
    GameState, Player, PlayerMetrics, MetricsUpdateEvent,
    ShotResult
)


class MetricsTracker:
    """
    Calculates and tracks game metrics for visualization.
    """

    def calculate_player_metrics(
        self,
        player: Player,
        opponent: Player
    ) -> PlayerMetrics:
        """Calculate all metrics for a player."""
        
        shots_fired = len(player.shots_fired)
        hits = len([s for s in player.shots_fired if s.result in [ShotResult.HIT, ShotResult.SUNK]])
        misses = shots_fired - hits
        accuracy = (hits / shots_fired * 100) if shots_fired > 0 else 0.0
        
        # Ships remaining (player's own ships)
        ships_remaining = len([s for s in player.ships if not s.is_sunk])
        ships_lost = len(player.ships) - ships_remaining
        
        # Ships sunk (opponent ships this player has sunk)
        ships_sunk = len([s for s in opponent.ships if s.is_sunk])
        
        # Average response time
        if player.response_times_ms:
            avg_response_time_ms = sum(player.response_times_ms) / len(player.response_times_ms)
        else:
            avg_response_time_ms = 0.0
        
        # Win probability calculation
        win_probability = self._calculate_win_probability(player, opponent)
        
        return PlayerMetrics(
            shots_fired=shots_fired,
            hits=hits,
            misses=misses,
            accuracy=round(accuracy, 1),
            ships_remaining=ships_remaining,
            ships_lost=ships_lost,
            ships_sunk=ships_sunk,
            avg_response_time_ms=round(avg_response_time_ms, 0),
            win_probability=round(win_probability, 1)
        )

    def _calculate_win_probability(self, player: Player, opponent: Player) -> float:
        """
        Calculate win probability based on game state.
        
        Uses a heuristic based on:
        1. Remaining ship health (cells not yet hit)
        2. Recent accuracy trends
        3. Ships remaining count
        """
        # Calculate remaining health for each side
        player_health = sum(
            ship.size - len(ship.hits)
            for ship in player.ships
        )
        opponent_health = sum(
            ship.size - len(ship.hits)
            for ship in opponent.ships
        )
        
        total_health = player_health + opponent_health
        
        if total_health == 0:
            return 50.0
        
        # Base probability: how much damage has been dealt to opponent vs self
        # Higher opponent damage = higher win probability
        base_prob = (1 - (opponent_health / (player_health + opponent_health))) * 100
        
        # Accuracy bonus: better accuracy slightly increases win probability
        player_shots = len(player.shots_fired)
        if player_shots >= 5:
            player_hits = len([s for s in player.shots_fired if s.result != ShotResult.MISS])
            player_accuracy = player_hits / player_shots
            
            opponent_shots = len(opponent.shots_fired)
            if opponent_shots >= 5:
                opponent_hits = len([s for s in opponent.shots_fired if s.result != ShotResult.MISS])
                opponent_accuracy = opponent_hits / opponent_shots
                
                # Accuracy difference can shift probability by up to 10%
                accuracy_diff = player_accuracy - opponent_accuracy
                base_prob += accuracy_diff * 10
        
        # Clamp to valid range
        return max(5.0, min(95.0, base_prob))

    def get_metrics_update(self, game: GameState) -> MetricsUpdateEvent:
        """Generate a metrics update event for WebSocket broadcast."""
        player1_metrics = self.calculate_player_metrics(game.player1, game.player2)
        player2_metrics = self.calculate_player_metrics(game.player2, game.player1)
        
        return MetricsUpdateEvent(
            player1=player1_metrics,
            player2=player2_metrics
        )

    def get_metrics_dict(self, game: GameState) -> Dict[str, Any]:
        """Get metrics as a dictionary for JSON serialization."""
        update = self.get_metrics_update(game)
        return update.model_dump()


# Global metrics tracker instance
metrics_tracker = MetricsTracker()
