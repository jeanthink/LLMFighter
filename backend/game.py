"""
LLMFighter - Battleship Game Engine

Complete implementation of Battleship game logic:
- 10x10 grid
- Standard fleet placement with validation
- Shot validation and processing
- Hidden board view generation (CRITICAL)
- Win condition detection
"""

import random
from typing import List, Tuple, Optional
from datetime import datetime

from .models import (
    GameState, Player, Ship, Board, Cell, Shot,
    ShotResult, GameStatus, HiddenBoardView, PlayerInfo
)


# Standard Battleship fleet
FLEET_CONFIG = [
    ("Carrier", 5),
    ("Battleship", 4),
    ("Cruiser", 3),
    ("Submarine", 3),
    ("Destroyer", 2),
]


class GameEngine:
    """
    Core Battleship game engine.
    
    Handles all game logic including:
    - Board setup with random ship placement
    - Move validation and processing
    - Hidden board view generation (CRITICAL for LLM security)
    - Win condition detection
    """

    def __init__(self):
        self.games: dict[str, GameState] = {}

    def create_game(
        self,
        player1_model: str,
        player2_model: str,
        player1_name: str = "Player 1",
        player2_name: str = "Player 2"
    ) -> GameState:
        """Create a new game with randomly placed ships for both players."""
        
        # Create players with empty boards
        player1 = Player(
            id="player1",
            name=player1_name,
            model=player1_model,
            board=Board.create_empty(),
            ships=[]
        )
        player2 = Player(
            id="player2",
            name=player2_name,
            model=player2_model,
            board=Board.create_empty(),
            ships=[]
        )

        # Place ships for both players
        self._place_ships(player1)
        self._place_ships(player2)

        # Create game state
        game = GameState(
            player1=player1,
            player2=player2,
            current_player_id="player1",
            status=GameStatus.WAITING
        )

        self.games[game.game_id] = game
        return game

    def get_game(self, game_id: str) -> Optional[GameState]:
        """Get a game by ID."""
        return self.games.get(game_id)

    def start_game(self, game_id: str) -> bool:
        """Start a game that's in waiting status."""
        game = self.games.get(game_id)
        if not game or game.status != GameStatus.WAITING:
            return False
        
        game.status = GameStatus.IN_PROGRESS
        game.started_at = datetime.utcnow()
        return True

    def _place_ships(self, player: Player) -> None:
        """Randomly place all ships for a player."""
        for ship_name, ship_size in FLEET_CONFIG:
            placed = False
            attempts = 0
            max_attempts = 100

            while not placed and attempts < max_attempts:
                attempts += 1
                
                # Random starting position
                row = random.randint(0, 9)
                col = random.randint(0, 9)
                
                # Random orientation (0=horizontal, 1=vertical)
                horizontal = random.choice([True, False])

                # Try to place ship
                positions = self._get_ship_positions(row, col, ship_size, horizontal)
                
                if positions and self._can_place_ship(player.board, positions):
                    ship = Ship(name=ship_name, size=ship_size, positions=positions)
                    player.ships.append(ship)
                    
                    # Mark cells on board
                    for r, c in positions:
                        cell = player.board.cells[r][c]
                        cell.has_ship = True
                        cell.ship_name = ship_name
                    
                    placed = True

            if not placed:
                raise RuntimeError(f"Failed to place {ship_name} after {max_attempts} attempts")

    def _get_ship_positions(
        self, row: int, col: int, size: int, horizontal: bool
    ) -> Optional[List[Tuple[int, int]]]:
        """Calculate positions for a ship, return None if out of bounds."""
        positions = []
        
        for i in range(size):
            if horizontal:
                new_col = col + i
                if new_col >= 10:
                    return None
                positions.append((row, new_col))
            else:
                new_row = row + i
                if new_row >= 10:
                    return None
                positions.append((new_row, col))
        
        return positions

    def _can_place_ship(self, board: Board, positions: List[Tuple[int, int]]) -> bool:
        """Check if all positions are free (no overlap with existing ships)."""
        for row, col in positions:
            if board.cells[row][col].has_ship:
                return False
        return True

    def validate_move(self, game: GameState, row: int, col: int) -> Tuple[bool, str]:
        """
        Validate a move.
        Returns (is_valid, error_message).
        """
        # Check bounds
        if not (0 <= row < 10 and 0 <= col < 10):
            return False, f"Position ({row}, {col}) is out of bounds. Must be 0-9."

        # Get the opponent's board (where we're shooting)
        current_player = game.get_current_player()
        
        # Check if already shot at this position
        for shot in current_player.shots_fired:
            if shot.row == row and shot.col == col:
                return False, f"Position ({row}, {col}) has already been shot."

        return True, ""

    def process_move(
        self, game: GameState, row: int, col: int
    ) -> Tuple[ShotResult, Optional[str], bool]:
        """
        Process a validated move.
        
        Returns:
            - result: hit, miss, or sunk
            - ship_name: name of ship if hit/sunk, None if miss
            - ship_sunk: True if this shot sank a ship
        """
        current_player = game.get_current_player()
        opponent = game.get_opponent(current_player.id)
        
        # Get the target cell on opponent's board
        target_cell = opponent.board.cells[row][col]
        target_cell.is_shot = True

        if target_cell.has_ship:
            ship_name = target_cell.ship_name
            
            # Find the ship and register the hit
            for ship in opponent.ships:
                if ship.name == ship_name:
                    ship_sunk = ship.register_hit(row, col)
                    
                    result = ShotResult.SUNK if ship_sunk else ShotResult.HIT
                    
                    # Record the shot
                    shot = Shot(row=row, col=col, result=result, ship_name=ship_name)
                    current_player.shots_fired.append(shot)
                    
                    return result, ship_name, ship_sunk
            
            # Shouldn't happen, but fallback
            shot = Shot(row=row, col=col, result=ShotResult.HIT, ship_name=ship_name)
            current_player.shots_fired.append(shot)
            return ShotResult.HIT, ship_name, False
        else:
            # Miss
            shot = Shot(row=row, col=col, result=ShotResult.MISS)
            current_player.shots_fired.append(shot)
            return ShotResult.MISS, None, False

    def check_win_condition(self, game: GameState) -> Optional[str]:
        """
        Check if game is over.
        Returns winner player_id or None if game continues.
        """
        if game.player1.all_ships_sunk:
            return "player2"
        if game.player2.all_ships_sunk:
            return "player1"
        return None

    def end_game(self, game: GameState, winner_id: str) -> None:
        """Mark game as finished with winner."""
        game.status = GameStatus.FINISHED
        game.winner = winner_id
        game.finished_at = datetime.utcnow()

    # =========================================================================
    # CRITICAL: Hidden Board View Generation
    # =========================================================================

    def get_hidden_board_view(self, game: GameState, player_id: str) -> HiddenBoardView:
        """
        Generate the hidden board view for an LLM.
        
        CRITICAL SECURITY: This method enforces the hidden board constraint.
        - The player sees their OWN board with ships visible
        - The player sees ONLY their shot results on opponent board
        - The opponent's ship positions are NEVER included
        """
        player = game.player1 if player_id == "player1" else game.player2
        opponent = game.get_opponent(player_id)

        own_board_ascii = self._render_own_board(player, opponent)
        opponent_board_ascii = self._render_opponent_board(player, opponent)
        
        own_ships_remaining = [
            f"{ship.name}({ship.size})" 
            for ship in player.ships 
            if not ship.is_sunk
        ]
        
        opponent_ships_remaining_count = len([s for s in opponent.ships if not s.is_sunk])
        
        shots_fired = len(player.shots_fired)
        hits = len([s for s in player.shots_fired if s.result in [ShotResult.HIT, ShotResult.SUNK]])
        accuracy = (hits / shots_fired * 100) if shots_fired > 0 else 0.0

        return HiddenBoardView(
            own_board_ascii=own_board_ascii,
            opponent_board_ascii=opponent_board_ascii,
            own_ships_remaining=own_ships_remaining,
            opponent_ships_remaining_count=opponent_ships_remaining_count,
            shots_fired=shots_fired,
            hits=hits,
            accuracy=round(accuracy, 1)
        )

    def _render_own_board(self, player: Player, opponent: Player) -> str:
        """
        Render player's own board showing:
        - S: Ship cell
        - H: Ship cell hit by opponent
        - M: Empty cell where opponent missed
        - .: Empty water
        """
        lines = ["  A B C D E F G H I J"]
        
        # Build a set of opponent's shots on this player's board
        opponent_shots = {(s.row, s.col): s for s in opponent.shots_fired}
        
        for row in range(10):
            row_str = f"{row} "
            for col in range(10):
                cell = player.board.cells[row][col]
                shot = opponent_shots.get((row, col))
                
                if shot:
                    if cell.has_ship:
                        row_str += "H "  # Hit on my ship
                    else:
                        row_str += "M "  # Opponent missed
                elif cell.has_ship:
                    row_str += "S "  # My ship (not hit)
                else:
                    row_str += ". "  # Empty water
            
            lines.append(row_str.rstrip())
        
        return "\n".join(lines)

    def _render_opponent_board(self, player: Player, opponent: Player) -> str:
        """
        Render what player knows about opponent's board:
        - X: Cell that is part of a fully sunk ship (safe to reveal — player hit all cells)
        - H: Player's hit (ship not yet sunk)
        - M: Player's miss
        - .: Not shot yet (NEVER shows opponent ships)

        CRITICAL: This NEVER reveals opponent ship positions beyond confirmed hits.
        Sunk ship cells show as X because the player's own shots found them all.
        """
        lines = ["  A B C D E F G H I J"]

        # Names of opponent ships that are fully sunk
        sunk_ship_names = {ship.name for ship in opponent.ships if ship.is_sunk}

        # Build a lookup of player's shots
        my_shots = {(s.row, s.col): s for s in player.shots_fired}

        for row in range(10):
            row_str = f"{row} "
            for col in range(10):
                shot = my_shots.get((row, col))

                if shot:
                    if shot.result == ShotResult.MISS:
                        row_str += "M "
                    elif shot.ship_name and shot.ship_name in sunk_ship_names:
                        row_str += "X "  # Part of a fully sunk ship
                    else:
                        row_str += "H "  # Hit, ship not yet sunk
                else:
                    row_str += ". "  # Unknown — NEVER reveal opponent ship positions

            lines.append(row_str.rstrip())

        return "\n".join(lines)

    def get_player_info(self, player: Player) -> PlayerInfo:
        """Get minimal player info for events."""
        return PlayerInfo(id=player.id, name=player.name, model=player.model)

    def get_player_ship_positions(self, player: Player) -> List[dict]:
        """Return each ship's name and positions as [[row, col], ...] for viewer broadcast."""
        return [
            {
                "name": ship.name,
                "positions": [[r, c] for r, c in ship.positions]
            }
            for ship in player.ships
        ]


# Global game engine instance
game_engine = GameEngine()
