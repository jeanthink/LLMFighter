"""
LLMFighter - FastAPI Application

Main application with:
- REST API endpoints for game management
- WebSocket for real-time game events
- Async game loop for LLM turn-based combat
"""

import os
import asyncio
from datetime import datetime
from pathlib import Path
from typing import Dict, Set, Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from .models import (
    NewGameRequest, NewGameResponse, GameStateResponse,
    GameStartedEvent, MoveMadeEvent, ChatMessage, GameOverEvent,
    MetricsUpdateEvent, ErrorEvent, PlayerInfo, GameStatus, HiddenBoardView
)
from .game import game_engine
from .llm_client import create_llm_player, get_display_name, LLMPlayer
from .metrics import metrics_tracker

# Load environment variables
load_dotenv()

# Configuration
TURN_DELAY_MS = int(os.getenv("TURN_DELAY_MS", "0"))
MAX_MOVE_RETRIES = int(os.getenv("MAX_MOVE_RETRIES", "3"))

# WebSocket connection manager
class ConnectionManager:
    """Manages WebSocket connections per game."""
    
    def __init__(self):
        self.active_connections: Dict[str, Set[WebSocket]] = {}
    
    async def connect(self, game_id: str, websocket: WebSocket):
        await websocket.accept()
        if game_id not in self.active_connections:
            self.active_connections[game_id] = set()
        self.active_connections[game_id].add(websocket)
    
    def disconnect(self, game_id: str, websocket: WebSocket):
        if game_id in self.active_connections:
            self.active_connections[game_id].discard(websocket)
    
    async def broadcast(self, game_id: str, message: dict):
        if game_id in self.active_connections:
            dead_connections = set()
            for connection in self.active_connections[game_id]:
                try:
                    await connection.send_json(message)
                except Exception:
                    dead_connections.add(connection)
            # Clean up dead connections
            for conn in dead_connections:
                self.active_connections[game_id].discard(conn)


manager = ConnectionManager()

# Track running game loops
running_games: Dict[str, asyncio.Task] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    yield
    # Cancel all running games on shutdown
    for task in running_games.values():
        task.cancel()


# Create FastAPI app
app = FastAPI(
    title="LLMFighter",
    description="Naval Battleship where LLMs compete in real-time",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware for development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files - frontend
frontend_path = Path(__file__).parent.parent / "frontend"
if frontend_path.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_path)), name="static")


# =============================================================================
# REST API Endpoints
# =============================================================================

@app.get("/")
async def serve_frontend():
    """Serve the main frontend page."""
    index_path = frontend_path / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"message": "LLMFighter API - Frontend not found"}


@app.post("/api/game/new", response_model=NewGameResponse)
async def create_game(request: NewGameRequest):
    """Create a new game with specified LLM models."""
    try:
        game = game_engine.create_game(
            player1_model=request.player1_model,
            player2_model=request.player2_model,
            player1_name=request.player1_name,
            player2_name=request.player2_name
        )
        return NewGameResponse(
            game_id=game.game_id,
            status=game.status
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/game/{game_id}", response_model=GameStateResponse)
async def get_game(game_id: str):
    """Get current game state."""
    game = game_engine.get_game(game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    
    return GameStateResponse(
        game_id=game.game_id,
        status=game.status,
        player1=PlayerInfo(
            id=game.player1.id,
            name=game.player1.name,
            model=game.player1.model
        ),
        player2=PlayerInfo(
            id=game.player2.id,
            name=game.player2.name,
            model=game.player2.model
        ),
        current_player=game.current_player_id,
        turn_count=game.turn_count,
        winner=game.winner
    )


@app.post("/api/game/{game_id}/start")
async def start_game(game_id: str):
    """Start the game loop."""
    game = game_engine.get_game(game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    
    if game.status == GameStatus.IN_PROGRESS:
        raise HTTPException(status_code=400, detail="Game already in progress")
    
    if game.status == GameStatus.FINISHED:
        raise HTTPException(status_code=400, detail="Game already finished")
    
    # Start the game
    if not game_engine.start_game(game_id):
        raise HTTPException(status_code=500, detail="Failed to start game")
    
    # Launch game loop as background task
    task = asyncio.create_task(game_loop(game_id))
    running_games[game_id] = task
    
    return {"status": "started", "game_id": game_id}


# =============================================================================
# WebSocket Endpoint
# =============================================================================

@app.websocket("/ws/{game_id}")
async def websocket_endpoint(websocket: WebSocket, game_id: str):
    """WebSocket connection for real-time game events."""
    game = game_engine.get_game(game_id)
    if not game:
        await websocket.close(code=4004, reason="Game not found")
        return
    
    await manager.connect(game_id, websocket)
    
    try:
        # Send initial game state if in progress
        if game.status == GameStatus.IN_PROGRESS:
            await websocket.send_json(
                GameStartedEvent(
                    game_id=game.game_id,
                    player1=game_engine.get_player_info(game.player1),
                    player2=game_engine.get_player_info(game.player2),
                    first_player=game.current_player_id,
                    player1_ships=game_engine.get_player_ship_positions(game.player1),
                    player2_ships=game_engine.get_player_ship_positions(game.player2),
                ).model_dump()
            )
        
        # Keep connection alive and handle any client messages
        while True:
            try:
                data = await websocket.receive_text()
                # Currently we don't expect client messages, but could add features later
            except WebSocketDisconnect:
                break
    finally:
        manager.disconnect(game_id, websocket)


# =============================================================================
# Game Loop (Background Task)
# =============================================================================

async def game_loop(game_id: str):
    """
    Main game loop - runs as async background task.
    
    1. Get current player's hidden board view
    2. Call LLM API
    3. Validate and process move
    4. Broadcast events
    5. Check win condition
    6. Switch player
    7. Repeat
    """
    game = game_engine.get_game(game_id)
    if not game:
        return
    
    # Create LLM players
    try:
        llm_player1 = create_llm_player(game.player1.model, game.player1.name, game.player1.id)
        llm_player2 = create_llm_player(game.player2.model, game.player2.name, game.player2.id)
    except Exception as e:
        await manager.broadcast(game_id, ErrorEvent(
            message="Failed to initialize LLM players",
            details=str(e)
        ).model_dump())
        return
    
    llm_players = {
        "player1": llm_player1,
        "player2": llm_player2
    }
    
    # Broadcast game started
    await manager.broadcast(game_id, GameStartedEvent(
        game_id=game.game_id,
        player1=game_engine.get_player_info(game.player1),
        player2=game_engine.get_player_info(game.player2),
        first_player=game.current_player_id,
        player1_ships=game_engine.get_player_ship_positions(game.player1),
        player2_ships=game_engine.get_player_ship_positions(game.player2),
    ).model_dump())
    
    # Initial metrics broadcast
    metrics_update = metrics_tracker.get_metrics_update(game)
    await manager.broadcast(game_id, metrics_update.model_dump())
    
    # Sequential prefetch — await P1 then P2 before the loop so the game never
    # stalls mid-battle waiting for API calls. Sequential avoids concurrent-request
    # rate limits (some models allow only 1 in-flight request at a time).
    async def _prefetch_player(llm: LLMPlayer, hidden_view: HiddenBoardView, player: Any) -> None:
        try:
            r, c, msg, _ = await llm.make_move(
                hidden_view, player.shots_fired, game.chat_history, 1
            )
            llm._move_queue.insert(0, (r, c, msg))
        except Exception:
            pass  # game loop will make its own API call on demand

    p1_hidden = game_engine.get_hidden_board_view(game, game.player1.id)
    p2_hidden = game_engine.get_hidden_board_view(game, game.player2.id)
    await _prefetch_player(llm_player1, p1_hidden, game.player1)
    await _prefetch_player(llm_player2, p2_hidden, game.player2)

    # Main game loop
    while game.status == GameStatus.IN_PROGRESS:
        current_player = game.get_current_player()
        current_llm = llm_players[current_player.id]
        
        # Get hidden board view (CRITICAL - enforces hidden board constraint)
        hidden_view = game_engine.get_hidden_board_view(game, current_player.id)
        
        # Get move from LLM
        try:
            row, col, chat_msg, response_time_ms = await current_llm.make_move(
                hidden_view=hidden_view,
                shot_history=current_player.shots_fired,
                chat_history=game.chat_history,
                max_retries=MAX_MOVE_RETRIES
            )
            
            # Track response time
            current_player.response_times_ms.append(response_time_ms)
            
        except Exception as e:
            # Broadcast error but continue with random move
            await manager.broadcast(game_id, ErrorEvent(
                message=f"LLM error for {current_player.name}",
                details=str(e)
            ).model_dump())
            print(f"LLM error for {current_player.name}: {e}")
            # Use fallback random move
            row, col = current_llm._get_random_valid_move(hidden_view)
            chat_msg = "Communications disrupted. Firing on last known heading!"
            response_time_ms = 0
        
        # Validate move
        is_valid, error = game_engine.validate_move(game, row, col)
        
        if not is_valid:
            # LLM gave invalid move after all retries — use random fallback
            row, col = current_llm._get_random_valid_move(hidden_view)
            chat_msg = f"Recalculating... Targeting sector {chr(ord('A') + col)}{row}!"
        
        # Process the move
        result, ship_name, ship_sunk = game_engine.process_move(game, row, col)
        game.turn_count += 1
        
        # Determine next player
        next_player_id = "player2" if current_player.id == "player1" else "player1"
        
        # Broadcast move
        opponent_for_move = game.get_opponent(current_player.id)
        sunk_ship_positions = None
        if ship_sunk and ship_name:
            for ship in opponent_for_move.ships:
                if ship.name == ship_name and ship.is_sunk:
                    sunk_ship_positions = [[r, c] for r, c in ship.positions]
                    break

        move_event = MoveMadeEvent(
            player=current_player.id,
            player_name=current_player.name,
            row=row,
            col=col,
            result=result,
            ship_name=ship_name,
            ship_sunk=ship_sunk,
            ship_positions=sunk_ship_positions,
            next_player=next_player_id,
            turn_number=game.turn_count
        )
        await manager.broadcast(game_id, move_event.model_dump())
        
        # Broadcast chat message if provided
        if chat_msg:
            chat_event = ChatMessage(
                player=current_player.id,
                player_name=current_player.name,
                message=chat_msg,
                timestamp=datetime.utcnow()
            )
            game.chat_history.append(chat_event)
            await manager.broadcast(game_id, chat_event.model_dump())
        
        # Broadcast metrics update
        metrics_update = metrics_tracker.get_metrics_update(game)
        await manager.broadcast(game_id, metrics_update.model_dump())
        
        # Check win condition
        winner = game_engine.check_win_condition(game)
        if winner:
            game_engine.end_game(game, winner)
            
            winner_player = game.player1 if winner == "player1" else game.player2
            final_metrics = metrics_tracker.get_metrics_update(game)
            
            game_over_event = GameOverEvent(
                winner=winner,
                winner_name=winner_player.name,
                total_turns=game.turn_count,
                reason="All opponent ships destroyed",
                final_metrics=final_metrics
            )
            await manager.broadcast(game_id, game_over_event.model_dump())
            break
        
        # Switch player
        game.switch_player()
        
        # Delay between turns for viewing
        await asyncio.sleep(TURN_DELAY_MS / 1000)
    
    # Clean up
    if game_id in running_games:
        del running_games[game_id]


# =============================================================================
# Health Check
# =============================================================================

@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "active_games": len(game_engine.games),
        "running_loops": len(running_games)
    }
