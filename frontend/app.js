/**
 * LLMFighter - Frontend Application
 * 
 * WebSocket client, board rendering, animations, and UI updates
 */

// =============================================================================
// State
// =============================================================================

const state = {
    gameId: null,
    ws: null,
    status: 'idle', // idle, waiting, playing, finished
    currentPlayer: null,
    player1: null,
    player2: null,
    boards: {
        board1: createEmptyBoard(),
        board2: createEmptyBoard()
    }
};

// =============================================================================
// Board Functions
// =============================================================================

function createEmptyBoard() {
    const board = [];
    for (let r = 0; r < 10; r++) {
        const row = [];
        for (let c = 0; c < 10; c++) {
            row.push({ hit: false, miss: false, ship: false, sunk: false });
        }
        board.push(row);
    }
    return board;
}

function renderBoard(boardId, boardData) {
    const boardEl = document.getElementById(boardId);
    if (!boardEl) return;
    
    boardEl.innerHTML = '';
    
    // Column headers
    const colLabels = ['', 'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J'];
    colLabels.forEach(label => {
        const headerEl = document.createElement('div');
        headerEl.className = 'board-header';
        headerEl.textContent = label;
        boardEl.appendChild(headerEl);
    });
    
    // Rows
    for (let r = 0; r < 10; r++) {
        // Row label
        const rowLabel = document.createElement('div');
        rowLabel.className = 'board-row-label';
        rowLabel.textContent = r.toString();
        boardEl.appendChild(rowLabel);
        
        // Cells
        for (let c = 0; c < 10; c++) {
            const cell = document.createElement('div');
            cell.className = 'cell';
            cell.dataset.row = r;
            cell.dataset.col = c;
            
            const cellData = boardData[r][c];
            if (cellData.hit) {
                cell.classList.add('hit');
            } else if (cellData.miss) {
                cell.classList.add('miss');
            }
            if (cellData.sunk) {
                cell.classList.add('sunk');
            }
            
            boardEl.appendChild(cell);
        }
    }
}

function updateCell(boardId, row, col, result, shipSunk) {
    const boardEl = document.getElementById(boardId);
    if (!boardEl) return;
    
    // Find the cell (accounting for headers: row 0 is headers, col 0 is row labels)
    const cellIndex = (row + 1) * 11 + (col + 1);
    const cell = boardEl.children[cellIndex];
    
    if (!cell) return;
    
    // Update state
    const boardKey = boardId === 'board1' ? 'board1' : 'board2';
    
    if (result === 'hit' || result === 'sunk') {
        state.boards[boardKey][row][col].hit = true;
        cell.classList.add('hit');
        if (shipSunk) {
            state.boards[boardKey][row][col].sunk = true;
            cell.classList.add('sunk');
        }
    } else if (result === 'miss') {
        state.boards[boardKey][row][col].miss = true;
        cell.classList.add('miss');
    }
    
    return cell;
}

// =============================================================================
// Animation System
// =============================================================================

function animateMissile(fromX, fromY, toX, toY, callback) {
    const effectsLayer = document.getElementById('effects-layer');
    const missile = document.createElement('div');
    missile.className = 'missile';
    effectsLayer.appendChild(missile);
    
    // Start position (off screen or edge)
    missile.style.left = fromX + 'px';
    missile.style.top = fromY + 'px';
    
    // Calculate angle
    const angle = Math.atan2(toY - fromY, toX - fromX) * (180 / Math.PI);
    missile.style.transform = `rotate(${angle}deg)`;
    
    // Animate
    const duration = 400;
    const startTime = performance.now();
    
    function animate(currentTime) {
        const elapsed = currentTime - startTime;
        const progress = Math.min(elapsed / duration, 1);
        
        // Easing
        const easeProgress = 1 - Math.pow(1 - progress, 3);
        
        const currentX = fromX + (toX - fromX) * easeProgress;
        const currentY = fromY + (toY - fromY) * easeProgress;
        
        missile.style.left = currentX + 'px';
        missile.style.top = currentY + 'px';
        
        if (progress < 1) {
            requestAnimationFrame(animate);
        } else {
            missile.remove();
            if (callback) callback();
        }
    }
    
    requestAnimationFrame(animate);
}

function animateExplosion(x, y) {
    const effectsLayer = document.getElementById('effects-layer');
    const explosion = document.createElement('div');
    explosion.className = 'explosion';
    explosion.style.left = x + 'px';
    explosion.style.top = y + 'px';
    effectsLayer.appendChild(explosion);
    
    // Create particles
    const particleCount = 12;
    for (let i = 0; i < particleCount; i++) {
        const particle = document.createElement('div');
        particle.className = 'explosion-particle';
        
        const angle = (i / particleCount) * Math.PI * 2;
        const distance = 30 + Math.random() * 20;
        const duration = 300 + Math.random() * 200;
        
        particle.style.left = '50%';
        particle.style.top = '50%';
        particle.style.transform = 'translate(-50%, -50%)';
        
        explosion.appendChild(particle);
        
        // Animate particle
        particle.animate([
            { 
                transform: 'translate(-50%, -50%) scale(1)',
                opacity: 1
            },
            {
                transform: `translate(${Math.cos(angle) * distance}px, ${Math.sin(angle) * distance}px) scale(0)`,
                opacity: 0
            }
        ], {
            duration: duration,
            easing: 'ease-out',
            fill: 'forwards'
        });
    }
    
    // Remove after animation
    setTimeout(() => explosion.remove(), 600);
}

function animateSplash(x, y) {
    const effectsLayer = document.getElementById('effects-layer');
    const splash = document.createElement('div');
    splash.className = 'splash';
    splash.style.left = x + 'px';
    splash.style.top = y + 'px';
    effectsLayer.appendChild(splash);
    
    setTimeout(() => splash.remove(), 600);
}

function getCellCenter(boardId, row, col) {
    const boardEl = document.getElementById(boardId);
    if (!boardEl) return { x: 0, y: 0 };
    
    const cellIndex = (row + 1) * 11 + (col + 1);
    const cell = boardEl.children[cellIndex];
    
    if (!cell) return { x: 0, y: 0 };
    
    const rect = cell.getBoundingClientRect();
    return {
        x: rect.left + rect.width / 2,
        y: rect.top + rect.height / 2
    };
}

// =============================================================================
// WebSocket & API
// =============================================================================

async function createGame() {
    const model1 = document.getElementById('model1').value;
    const model2 = document.getElementById('model2').value;
    
    // Get display names
    const model1Select = document.getElementById('model1');
    const model2Select = document.getElementById('model2');
    const name1 = model1Select.options[model1Select.selectedIndex].text;
    const name2 = model2Select.options[model2Select.selectedIndex].text;
    
    try {
        const response = await fetch('/api/game/new', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                player1_model: model1,
                player2_model: model2,
                player1_name: name1,
                player2_name: name2
            })
        });
        
        if (!response.ok) {
            throw new Error('Failed to create game');
        }
        
        const data = await response.json();
        state.gameId = data.game_id;
        state.status = 'waiting';
        
        // Update UI
        document.getElementById('player1-name').textContent = name1;
        document.getElementById('player2-name').textContent = name2;
        document.getElementById('player1-model').textContent = model1;
        document.getElementById('player2-model').textContent = model2;
        
        // Reset boards
        state.boards.board1 = createEmptyBoard();
        state.boards.board2 = createEmptyBoard();
        renderBoard('board1', state.boards.board1);
        renderBoard('board2', state.boards.board2);
        
        // Reset metrics
        resetMetrics();
        
        // Enable start button
        document.getElementById('btn-start').disabled = false;
        
        updateStatus('Fleet deployed. Ready to engage.');
        addChatMessage('system', null, `Fleets deployed. ${name1} vs ${name2}. Awaiting battle orders...`);
        
    } catch (error) {
        console.error('Error creating game:', error);
        addChatMessage('system', null, 'Error: Failed to deploy fleet. Check server connection.');
    }
}

async function startGame() {
    if (!state.gameId) return;
    
    try {
        // Connect WebSocket first
        connectWebSocket();
        
        // Start the game
        const response = await fetch(`/api/game/${state.gameId}/start`, {
            method: 'POST'
        });
        
        if (!response.ok) {
            throw new Error('Failed to start game');
        }
        
        state.status = 'playing';
        document.getElementById('btn-start').disabled = true;
        document.getElementById('btn-new-game').disabled = true;
        
        updateStatus('Battle in progress!', true);
        
    } catch (error) {
        console.error('Error starting game:', error);
        addChatMessage('system', null, 'Error: Failed to initiate battle.');
    }
}

function connectWebSocket() {
    if (state.ws) {
        state.ws.close();
    }
    
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/${state.gameId}`;
    
    state.ws = new WebSocket(wsUrl);
    
    state.ws.onopen = () => {
        console.log('WebSocket connected');
    };
    
    state.ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        handleWSMessage(data);
    };
    
    state.ws.onclose = () => {
        console.log('WebSocket disconnected');
    };
    
    state.ws.onerror = (error) => {
        console.error('WebSocket error:', error);
    };
}

function handleWSMessage(data) {
    console.log('WS message:', data.type, data);
    
    switch (data.type) {
        case 'game_started':
            handleGameStarted(data);
            break;
        case 'move_made':
            handleMoveMade(data);
            break;
        case 'chat_message':
            handleChatMessage(data);
            break;
        case 'metrics_update':
            handleMetricsUpdate(data);
            break;
        case 'game_over':
            handleGameOver(data);
            break;
        case 'error':
            handleError(data);
            break;
    }
}

// =============================================================================
// Event Handlers
// =============================================================================

function handleGameStarted(data) {
    state.player1 = data.player1;
    state.player2 = data.player2;
    state.currentPlayer = data.first_player;
    
    updateTurnIndicators();
    addChatMessage('system', null, 'Battle commenced! Good luck commanders.');
}

function handleMoveMade(data) {
    const { player, row, col, result, ship_name, ship_sunk, next_player, turn_number } = data;
    
    // Determine which board to update
    // Player 1's shots appear on board 2 (opponent's board from P1's view)
    // Player 2's shots appear on board 1 (opponent's board from P2's view)
    const targetBoard = player === 'player1' ? 'board2' : 'board1';
    
    // Get cell position for animation
    const cellPos = getCellCenter(targetBoard, row, col);
    
    // Start missile from edge
    const fromY = -50;
    const fromX = cellPos.x;
    
    animateMissile(fromX, fromY, cellPos.x, cellPos.y, () => {
        // Update cell
        updateCell(targetBoard, row, col, result, ship_sunk);
        
        // Play effect
        if (result === 'hit' || result === 'sunk') {
            animateExplosion(cellPos.x, cellPos.y);
        } else {
            animateSplash(cellPos.x, cellPos.y);
        }
    });
    
    // Update turn count
    document.getElementById('turn-count').textContent = turn_number;
    
    // Update current player
    state.currentPlayer = next_player;
    updateTurnIndicators();
}

function handleChatMessage(data) {
    addChatMessage(data.player, data.player_name, data.message);
}

function handleMetricsUpdate(data) {
    updatePlayerMetrics('player1', data.player1);
    updatePlayerMetrics('player2', data.player2);
}

function handleGameOver(data) {
    state.status = 'finished';
    
    // Show winner overlay
    const overlay = document.getElementById('winner-overlay');
    document.getElementById('winner-name').textContent = data.winner_name;
    document.getElementById('winner-stats').textContent = 
        `Victory in ${data.total_turns} turns`;
    
    overlay.classList.add('active');
    
    // Update status
    updateStatus(`Victory: ${data.winner_name}`, false, true);
    
    // Re-enable new game button
    document.getElementById('btn-new-game').disabled = false;
    
    addChatMessage('system', null, `🏆 ${data.winner_name} wins! ${data.reason}`);
}

function handleError(data) {
    console.error('Game error:', data.message, data.details);
    addChatMessage('system', null, `⚠️ ${data.message}`);
}

// =============================================================================
// UI Updates
// =============================================================================

function updateStatus(text, active = false, finished = false) {
    const indicator = document.getElementById('status-indicator');
    const statusText = indicator.querySelector('.status-text');
    
    statusText.textContent = text;
    
    indicator.classList.remove('active', 'finished');
    if (active) indicator.classList.add('active');
    if (finished) indicator.classList.add('finished');
}

function updateTurnIndicators() {
    const p1Indicator = document.getElementById('player1-turn-indicator');
    const p2Indicator = document.getElementById('player2-turn-indicator');
    
    const p1Badge = p1Indicator.querySelector('.turn-badge');
    const p2Badge = p2Indicator.querySelector('.turn-badge');
    
    const p1Section = document.querySelector('.player-section.player1');
    const p2Section = document.querySelector('.player-section.player2');
    
    if (state.currentPlayer === 'player1') {
        p1Badge.textContent = 'FIRING';
        p1Badge.classList.add('active');
        p1Section.classList.add('active');
        
        p2Badge.textContent = 'WAITING';
        p2Badge.classList.remove('active');
        p2Section.classList.remove('active');
    } else {
        p2Badge.textContent = 'FIRING';
        p2Badge.classList.add('active');
        p2Section.classList.add('active');
        
        p1Badge.textContent = 'WAITING';
        p1Badge.classList.remove('active');
        p1Section.classList.remove('active');
    }
}

function updatePlayerMetrics(playerId, metrics) {
    const prefix = playerId === 'player1' ? 'player1' : 'player2';
    
    document.getElementById(`${prefix}-accuracy`).textContent = `${metrics.accuracy}%`;
    document.getElementById(`${prefix}-shots`).textContent = metrics.shots_fired;
    document.getElementById(`${prefix}-hits`).textContent = metrics.hits;
    document.getElementById(`${prefix}-sunk`).textContent = metrics.ships_sunk;
    document.getElementById(`${prefix}-response`).textContent = `${Math.round(metrics.avg_response_time_ms)}ms`;
    document.getElementById(`${prefix}-prob`).textContent = `${metrics.win_probability}%`;
    document.getElementById(`${prefix}-prob-fill`).style.width = `${metrics.win_probability}%`;
}

function resetMetrics() {
    ['player1', 'player2'].forEach(prefix => {
        document.getElementById(`${prefix}-accuracy`).textContent = '0%';
        document.getElementById(`${prefix}-shots`).textContent = '0';
        document.getElementById(`${prefix}-hits`).textContent = '0';
        document.getElementById(`${prefix}-sunk`).textContent = '0';
        document.getElementById(`${prefix}-response`).textContent = '0ms';
        document.getElementById(`${prefix}-prob`).textContent = '50%';
        document.getElementById(`${prefix}-prob-fill`).style.width = '50%';
    });
    
    document.getElementById('turn-count').textContent = '0';
}

function addChatMessage(player, playerName, message) {
    const feed = document.getElementById('chat-feed');
    
    const msgEl = document.createElement('div');
    msgEl.className = `chat-message ${player}`;
    
    if (player !== 'system') {
        const senderEl = document.createElement('div');
        senderEl.className = 'chat-sender';
        senderEl.textContent = playerName || player;
        msgEl.appendChild(senderEl);
    }
    
    const textEl = document.createElement('span');
    textEl.className = 'chat-text';
    textEl.textContent = message;
    msgEl.appendChild(textEl);
    
    const timeEl = document.createElement('div');
    timeEl.className = 'chat-time';
    timeEl.textContent = new Date().toLocaleTimeString();
    msgEl.appendChild(timeEl);
    
    feed.appendChild(msgEl);
    feed.scrollTop = feed.scrollHeight;
}

// =============================================================================
// Initialization
// =============================================================================

function init() {
    // Render empty boards
    renderBoard('board1', state.boards.board1);
    renderBoard('board2', state.boards.board2);
    
    // Button handlers
    document.getElementById('btn-new-game').addEventListener('click', createGame);
    document.getElementById('btn-start').addEventListener('click', startGame);
    document.getElementById('btn-play-again').addEventListener('click', () => {
        document.getElementById('winner-overlay').classList.remove('active');
        createGame();
    });
    
    // Initial status
    updateStatus('Ready to Deploy');
}

// Start when DOM is ready
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
} else {
    init();
}
