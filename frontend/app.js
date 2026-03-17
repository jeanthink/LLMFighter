/**
 * LLM Battleship Sim — Frontend Application
 *
 * Architecture:
 *   GameState        — tracks both boards and game metadata
 *   AnimationQueue   — serializes all animations so they play one at a time
 *   WebSocketManager — manages WS connection with auto-reconnect
 *   BoardRenderer    — renders and updates the 10x10 grids
 *   MetricsDisplay   — updates all metric panels
 *   Controls         — start/restart UI, model selection
 *   EffectsEngine    — canvas missile arcs + DOM explosion/splash particles
 */

'use strict';

// =============================================================================
// Constants
// =============================================================================

const COL_LABELS = ['A','B','C','D','E','F','G','H','I','J'];
const ROW_LABELS = ['1','2','3','4','5','6','7','8','9','10'];
const API_BASE   = '';   // same origin
const WS_PROTOCOL = window.location.protocol === 'https:' ? 'wss:' : 'ws:';

// Ship display names → icons mapping (for fleet status panel)
const SHIP_ICONS = {
    'Carrier':    '🚢',
    'Battleship': '🛥️',
    'Cruiser':    '⛵',
    'Submarine':  '🤿',
    'Destroyer':  '🚤',
};

// =============================================================================
// GameState
// =============================================================================

class GameState {
    constructor() {
        this.reset();
    }

    reset() {
        this.gameId        = null;
        this.status        = 'idle';  // idle | waiting | playing | finished
        this.currentPlayer = null;
        this.turnNumber    = 0;
        this.player1       = null;    // { id, name, model }
        this.player2       = null;
        // board[row][col] = { hit, miss, sunk, ship }
        this.board1        = this._emptyBoard();
        this.board2        = this._emptyBoard();
        // Track sunk ships per player for fleet panel
        this.sunk1         = new Set();  // sunk ship names on board1
        this.sunk2         = new Set();
    }

    _emptyBoard() {
        return Array.from({ length: 10 }, () =>
            Array.from({ length: 10 }, () => ({
                hit: false, miss: false, sunk: false, ship: false
            }))
        );
    }

    applyMove(player, row, col, result, shipName, shipSunk) {
        const board = player === 'player1' ? this.board2 : this.board1;
        const cell  = board[row][col];

        if (result === 'hit' || result === 'sunk') {
            cell.hit  = true;
            if (shipSunk) {
                cell.sunk = true;
                const sunkSet = player === 'player1' ? this.sunk2 : this.sunk1;
                if (shipName) sunkSet.add(shipName);
            }
        } else {
            cell.miss = true;
        }
    }
}

// =============================================================================
// AnimationQueue — ensures animations play one after another
// =============================================================================

class AnimationQueue {
    constructor() {
        this._queue   = [];
        this._running = false;
    }

    /** Push a function that returns a Promise (or calls resolve when done). */
    enqueue(animFn) {
        return new Promise((resolve) => {
            this._queue.push({ animFn, resolve });
            if (!this._running) this._flush();
        });
    }

    async _flush() {
        this._running = true;
        while (this._queue.length > 0) {
            const { animFn, resolve } = this._queue.shift();
            await new Promise((innerResolve) => {
                // animFn receives a done() callback
                animFn(innerResolve);
            });
            resolve();
        }
        this._running = false;
    }
}

// =============================================================================
// WebSocketManager
// =============================================================================

class WebSocketManager {
    constructor(onMessage) {
        this._onMessage      = onMessage;
        this._ws             = null;
        this._gameId         = null;
        this._reconnectDelay = 1000;
        this._maxDelay       = 16000;
        this._shouldReconnect = false;
    }

    connect(gameId) {
        this._gameId          = gameId;
        this._shouldReconnect = true;
        this._reconnectDelay  = 1000;
        this._open();
    }

    disconnect() {
        this._shouldReconnect = false;
        if (this._ws) {
            this._ws.close();
            this._ws = null;
        }
    }

    _open() {
        const url = `${WS_PROTOCOL}//${window.location.host}/ws/${this._gameId}`;
        this._ws = new WebSocket(url);

        this._ws.onopen = () => {
            this._reconnectDelay = 1000;
            Controls.setConnectionStatus('connected');
            console.log('[WS] Connected to', url);
        };

        this._ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                this._onMessage(data);
            } catch (e) {
                console.error('[WS] Failed to parse message:', e);
            }
        };

        this._ws.onclose = (evt) => {
            Controls.setConnectionStatus('offline');
            if (this._shouldReconnect && evt.code !== 1000) {
                console.log(`[WS] Disconnected. Reconnecting in ${this._reconnectDelay}ms…`);
                setTimeout(() => {
                    this._reconnectDelay = Math.min(this._reconnectDelay * 2, this._maxDelay);
                    this._open();
                }, this._reconnectDelay);
            }
        };

        this._ws.onerror = (error) => {
            console.error('[WS] Error:', error);
            Controls.setConnectionStatus('error');
        };
    }
}

// =============================================================================
// BoardRenderer
// =============================================================================

class BoardRenderer {
    /**
     * Render an empty 10×10 board with headers into the given DOM element.
     * Grid layout: 1 corner + 10 col headers = 11 cells wide
     *              1 row label + 10 cells per row
     */
    static render(boardId) {
        const el = document.getElementById(boardId);
        if (!el) return;
        el.innerHTML = '';

        // Corner cell
        const corner = document.createElement('div');
        corner.className = 'board-corner';
        el.appendChild(corner);

        // Column headers (A–J)
        COL_LABELS.forEach(label => {
            const h = document.createElement('div');
            h.className = 'board-col-header';
            h.textContent = label;
            el.appendChild(h);
        });

        // Rows
        for (let r = 0; r < 10; r++) {
            // Row label (1–10)
            const rl = document.createElement('div');
            rl.className = 'board-row-header';
            rl.textContent = ROW_LABELS[r];
            el.appendChild(rl);

            // 10 cells
            for (let c = 0; c < 10; c++) {
                const cell = document.createElement('div');
                cell.className = 'cell';
                cell.id = `${boardId}-${r}-${c}`;
                cell.dataset.row = r;
                cell.dataset.col = c;

                const content = document.createElement('span');
                content.className = 'cell-content';
                cell.appendChild(content);

                el.appendChild(cell);
            }
        }
    }

    static getCell(boardId, row, col) {
        return document.getElementById(`${boardId}-${row}-${col}`);
    }

    /** Return the center { x, y } of a cell in viewport coordinates. */
    static getCellCenter(boardId, row, col) {
        const cell = this.getCell(boardId, row, col);
        if (!cell) return { x: 0, y: 0 };
        const r = cell.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    }

    static applyHit(boardId, row, col, isSunk = false) {
        const cell = this.getCell(boardId, row, col);
        if (!cell) return;
        const content = cell.querySelector('.cell-content');

        cell.classList.remove('miss', 'ship');
        cell.classList.add('hit');
        if (isSunk) cell.classList.add('sunk');

        if (content) content.textContent = isSunk ? '💀' : '🔥';
    }

    static applyMiss(boardId, row, col) {
        const cell = this.getCell(boardId, row, col);
        if (!cell) return;
        const content = cell.querySelector('.cell-content');

        cell.classList.add('miss');
        if (content) content.textContent = '•';
    }

    /** Mark all cells of a sunk ship red — called when server sends ship positions */
    static markShipSunk(boardId, positions) {
        positions.forEach(([row, col]) => {
            const cell = this.getCell(boardId, row, col);
            if (!cell) return;
            cell.classList.add('hit', 'sunk');
            cell.classList.remove('ship');
            const content = cell.querySelector('.cell-content');
            if (content) content.textContent = '💀';
        });
    }

    /** Render viewer-only ship positions on a board (spectator view) */
    static renderShips(boardId, ships) {
        if (!ships) return;
        ships.forEach(ship => {
            (ship.positions || []).forEach(([row, col]) => {
                const cell = this.getCell(boardId, row, col);
                if (!cell) return;
                cell.classList.add('ship');
                cell.dataset.shipName = ship.name || '';
            });
        });
        this.renderShipImages(boardId, ships);
    }

    /** Generate top-down SVG ship silhouette for the given ship name and orientation */
    static _shipSVG(shipName, isHorizontal) {
        // All paths designed for viewBox "0 0 500 100" (horizontal)
        const shapes = {
            Carrier:    { hull: 'M 10,35 L 455,18 L 492,50 L 455,82 L 10,65 Z',       deck: 'M 85,28 L 375,21 L 375,79 L 85,72 Z' },
            Battleship: { hull: 'M 10,33 L 388,16 L 428,50 L 388,84 L 10,67 Z',       deck: 'M 75,26 L 315,19 L 315,81 L 75,74 Z' },
            Cruiser:    { hull: 'M 10,34 L 280,16 L 318,50 L 280,84 L 10,66 Z',       deck: 'M 65,27 L 228,20 L 228,80 L 65,73 Z' },
            Submarine:  { hull: 'M 28,50 Q 28,14 72,14 L 258,14 Q 298,14 298,50 Q 298,86 258,86 L 72,86 Q 28,86 28,50 Z', deck: 'M 92,30 L 218,30 L 218,70 L 92,70 Z' },
            Destroyer:  { hull: 'M 10,37 L 158,20 L 196,50 L 158,80 L 10,63 Z',       deck: 'M 45,32 L 132,25 L 132,75 L 45,68 Z' },
        };
        const s = shapes[shipName] || shapes['Cruiser'];
        const W = 500, H = 100;

        if (isHorizontal) {
            return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
                <path d="${s.hull}" fill="#5a7890" stroke="#90bcd8" stroke-width="6" stroke-linejoin="round"/>
                <path d="${s.deck}" fill="#7090a8" stroke="none" opacity="0.8"/>
            </svg>`;
        } else {
            // Rotate 90° CW into a tall viewBox (H×W).
            // matrix(0,1,-1,0,H,0) maps (x,y) → (H-y, x), rotating the horizontal
            // ship so the bow points downward within the new H×W canvas.
            return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${H} ${W}" preserveAspectRatio="none">
                <g transform="matrix(0,1,-1,0,${H},0)">
                    <path d="${s.hull}" fill="#5a7890" stroke="#90bcd8" stroke-width="6" stroke-linejoin="round"/>
                    <path d="${s.deck}" fill="#7090a8" stroke="none" opacity="0.8"/>
                </g>
            </svg>`;
        }
    }

    /** Overlay semi-transparent ship silhouette images on the board using screen blend */
    static renderShipImages(boardId, ships) {
        const board = document.getElementById(boardId);
        if (!board) return;

        // Remove any stale overlays from a previous game
        board.querySelectorAll('.ship-image-overlay').forEach(el => el.remove());

        // Wait one frame so grid cells have been painted and have layout
        requestAnimationFrame(() => {
            const boardRect = board.getBoundingClientRect();

            ships.forEach(ship => {
                const positions = ship.positions || [];
                if (positions.length < 1) return;

                const isHorizontal = positions.length < 2 || positions[0][0] === positions[positions.length - 1][0];

                const firstCell = this.getCell(boardId, positions[0][0], positions[0][1]);
                const lastCell  = this.getCell(boardId, positions[positions.length - 1][0], positions[positions.length - 1][1]);
                if (!firstCell || !lastCell) return;

                const fr = firstCell.getBoundingClientRect();
                const lr = lastCell.getBoundingClientRect();

                const overlay = document.createElement('div');
                overlay.className = 'ship-image-overlay';
                overlay.style.cssText = `
                    position: absolute;
                    left: ${fr.left - boardRect.left}px;
                    top: ${fr.top - boardRect.top}px;
                    width: ${lr.right - fr.left}px;
                    height: ${lr.bottom - fr.top}px;
                    pointer-events: none;
                    mix-blend-mode: screen;
                    opacity: 0.5;
                    z-index: 2;
                `;
                overlay.innerHTML = this._shipSVG(ship.name, isHorizontal);
                board.appendChild(overlay);
            });
        });
    }

    /** Trigger shake animation on a group of cells (ship sunk celebration) */
    static shakeShip(boardId, positions) {
        positions.forEach(([row, col]) => {
            const cell = this.getCell(boardId, row, col);
            if (!cell) return;
            cell.style.animation = 'none';
            requestAnimationFrame(() => {
                cell.style.animation = 'sunkShake 0.5s ease-out';
            });
        });
    }
}

// =============================================================================
// EffectsEngine — canvas missile arc + DOM particles
// =============================================================================

class EffectsEngine {
    constructor() {
        this.canvas  = document.getElementById('missile-canvas');
        this.ctx     = this.canvas ? this.canvas.getContext('2d') : null;
        this.effects = document.getElementById('effects-layer');
        this._resize();
        window.addEventListener('resize', () => this._resize());
    }

    _resize() {
        if (!this.canvas) return;
        this.canvas.width  = window.innerWidth;
        this.canvas.height = window.innerHeight;
    }

    /**
     * Animate a missile arc from (x1,y1) to (x2,y2).
     * Returns a Promise that resolves when the animation completes.
     */
    fireMissile(x1, y1, x2, y2) {
        return new Promise((resolve) => {
            if (!this.ctx) { resolve(); return; }

            const duration = 600;
            const startTime = performance.now();
            const ctx = this.ctx;

            // Control point: midpoint lifted upward for arc
            const cpX = (x1 + x2) / 2;
            const cpY = Math.min(y1, y2) - 120 - Math.abs(x2 - x1) * 0.2;

            const trailHistory = [];

            const draw = (now) => {
                const t = Math.min((now - startTime) / duration, 1);
                const ease = t < 0.5
                    ? 2 * t * t
                    : -1 + (4 - 2 * t) * t; // ease in-out quad

                // Bezier point
                const bx = (1-ease)*(1-ease)*x1 + 2*(1-ease)*ease*cpX + ease*ease*x2;
                const by = (1-ease)*(1-ease)*y1 + 2*(1-ease)*ease*cpY + ease*ease*y2;

                trailHistory.push({ x: bx, y: by, t: ease });

                // Clear canvas
                ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);

                // Draw trail
                trailHistory.forEach((pt, i) => {
                    const age = ease - pt.t;
                    const alpha = Math.max(0, 1 - age * 8);
                    const size  = Math.max(0, 4 - age * 30);
                    if (alpha <= 0 || size <= 0) return;

                    ctx.beginPath();
                    ctx.arc(pt.x, pt.y, size, 0, Math.PI * 2);
                    ctx.fillStyle = `rgba(0, 212, 255, ${alpha * 0.6})`;
                    ctx.fill();
                });

                // Draw missile head
                ctx.save();
                ctx.shadowBlur  = 16;
                ctx.shadowColor = '#00d4ff';
                ctx.beginPath();
                ctx.arc(bx, by, 5, 0, Math.PI * 2);
                ctx.fillStyle = '#ffffff';
                ctx.fill();
                ctx.restore();

                if (t < 1) {
                    requestAnimationFrame(draw);
                } else {
                    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
                    resolve();
                }
            };

            requestAnimationFrame(draw);
        });
    }

    /**
     * Play explosion particles at the given viewport coordinates.
     */
    explode(x, y) {
        return new Promise((resolve) => {
            const count    = 16;
            const colors   = ['#ff3333', '#ff6600', '#ffaa00', '#ff4444', '#ffffff'];
            const layer    = this.effects;
            const duration = 600;

            const particles = [];
            for (let i = 0; i < count; i++) {
                const p   = document.createElement('div');
                const angle = (i / count) * Math.PI * 2 + Math.random() * 0.5;
                const dist  = 20 + Math.random() * 50;
                const size  = 4 + Math.random() * 6;
                const color = colors[Math.floor(Math.random() * colors.length)];

                p.className = 'explosion-particle';
                p.style.cssText = `
                    left: ${x}px; top: ${y}px;
                    width: ${size}px; height: ${size}px;
                    background: ${color};
                    box-shadow: 0 0 ${size * 2}px ${color};
                `;
                layer.appendChild(p);

                p.animate([
                    { transform: 'translate(-50%,-50%) scale(1)', opacity: 1 },
                    { transform: `translate(calc(-50% + ${Math.cos(angle)*dist}px), calc(-50% + ${Math.sin(angle)*dist}px)) scale(0)`, opacity: 0 }
                ], { duration, easing: 'ease-out', fill: 'forwards' });

                particles.push(p);
            }

            // Central flash
            const flash = document.createElement('div');
            flash.style.cssText = `
                position:absolute; left:${x}px; top:${y}px;
                width:40px; height:40px;
                border-radius:50%;
                background:radial-gradient(circle, rgba(255,200,0,0.9), transparent 70%);
                transform:translate(-50%,-50%) scale(0);
                pointer-events:none;
            `;
            layer.appendChild(flash);
            flash.animate([
                { transform: 'translate(-50%,-50%) scale(0)', opacity: 1 },
                { transform: 'translate(-50%,-50%) scale(2)', opacity: 0 }
            ], { duration: 400, easing: 'ease-out', fill: 'forwards' });

            setTimeout(() => {
                particles.forEach(p => p.remove());
                flash.remove();
                resolve();
            }, duration + 100);
        });
    }

    /**
     * Play splash rings at the given viewport coordinates.
     */
    splash(x, y) {
        return new Promise((resolve) => {
            const layer = this.effects;

            for (let i = 0; i < 3; i++) {
                const ring = document.createElement('div');
                ring.className = `splash-ring${i > 0 ? ' r2' : ''}`;
                ring.style.cssText = `
                    left: ${x}px; top: ${y}px;
                    width: ${20 + i * 16}px; height: ${20 + i * 16}px;
                    animation-delay: ${i * 0.08}s;
                    border-color: rgba(68, 136, 255, ${0.7 - i * 0.2});
                `;
                layer.appendChild(ring);
                setTimeout(() => ring.remove(), 800);
            }

            // Small water droplets
            for (let i = 0; i < 6; i++) {
                const drop = document.createElement('div');
                const angle = (i / 6) * Math.PI * 2;
                const dist  = 10 + Math.random() * 20;
                drop.style.cssText = `
                    position:absolute;
                    left:${x}px; top:${y}px;
                    width:3px; height:3px;
                    border-radius:50%;
                    background:rgba(100,180,255,0.8);
                    pointer-events:none;
                `;
                layer.appendChild(drop);
                drop.animate([
                    { transform: 'translate(-50%,-50%) scale(1)', opacity: 0.8 },
                    { transform: `translate(calc(-50% + ${Math.cos(angle)*dist}px), calc(-50% + ${Math.sin(angle)*dist - 20}px)) scale(0)`, opacity: 0 }
                ], { duration: 500, easing: 'ease-out', fill: 'forwards' });
                setTimeout(() => drop.remove(), 600);
            }

            setTimeout(resolve, 500);
        });
    }
}

// =============================================================================
// MetricsDisplay
// =============================================================================

class MetricsDisplay {
    static update(playerId, metrics) {
        const p = playerId; // 'player1' or 'player2'

        this._set(`${p}-shots`,    metrics.shots_fired ?? 0);
        this._set(`${p}-hits`,     metrics.hits ?? 0);
        this._set(`${p}-misses`,   metrics.misses ?? 0);
        this._set(`${p}-sunk`,     metrics.ships_lost ?? metrics.ships_sunk ?? 0);
        this._set(`${p}-accuracy`, `${this._fmt(metrics.accuracy ?? 0, 1)}%`);
        this._set(`${p}-prob`,     `${this._fmt(metrics.win_probability ?? 50, 1)}%`);

        const rt = metrics.avg_response_time_ms;
        this._set(`${p}-response`, rt != null ? `${Math.round(rt)}ms` : '—');

        this._setWidth(`${p}-accuracy-fill`, metrics.accuracy ?? 0);
        this._setWidth(`${p}-prob-fill`,     metrics.win_probability ?? 50);
    }

    static reset() {
        ['player1','player2'].forEach(p => {
            this._set(`${p}-shots`,    0);
            this._set(`${p}-hits`,     0);
            this._set(`${p}-misses`,   0);
            this._set(`${p}-sunk`,     0);
            this._set(`${p}-accuracy`, '0%');
            this._set(`${p}-prob`,     '50%');
            this._set(`${p}-response`, '—');
            this._setWidth(`${p}-accuracy-fill`, 0);
            this._setWidth(`${p}-prob-fill`,     50);
        });
    }

    static _set(id, value) {
        const el = document.getElementById(id);
        if (el) el.textContent = value;
    }

    static _setWidth(id, pct) {
        const el = document.getElementById(id);
        if (el) el.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    }

    static _fmt(n, decimals) {
        return Number(n).toFixed(decimals);
    }
}

// =============================================================================
// Newsfeed — scrolling bottom bar styled as a live news broadcast ticker
// =============================================================================

class Newsfeed {
    constructor() {
        this.el = document.getElementById('battle-ticker');
        this._messages = [];
        this._statCallCount = 0;

        // Pre-load dramatic standby headlines so the ticker scrolls from the start
        const standby = [
            '📡 LIVE COVERAGE — LLM BATTLESHIP SIMULATOR · AI Warfare Correspondent Network',
            '🔴 BREAKING — Two advanced AI systems are preparing for naval engagement · Stand by',
            '🎖️ ANALYSIS — Experts predict unprecedented display of machine tactical intelligence in tonight\'s battle',
            '⚓ DEVELOPING — Fleet commanders receiving final grid positioning data · Engagement imminent',
            '📊 INTELLIGENCE BRIEF — Both neural networks fully armed and awaiting orders · World watching',
            '🚨 LIVE — No shots fired yet · Analysts confirm tension at highest recorded levels',
        ];
        standby.forEach(m => this._messages.push(m));
        this._render();
    }

    /** Push a single news headline — replaces the old plain-text push */
    push(msg) {
        this._messages.push(msg);
        if (this._messages.length > 50) this._messages.shift();
        this._render();
    }

    /** Pick a random item from an array — for headline variety */
    _pick(arr) { return arr[Math.floor(Math.random() * arr.length)]; }

    /** Called on every metrics_update — auto-generates rotating live-correspondent stat headlines */
    updateStats(p1name, p2name, p1m, p2m) {
        this._statCallCount++;
        if (this._statCallCount % 2 !== 0) return;   // every 2nd update

        const p1prob  = (p1m.win_probability ?? 50).toFixed(1);
        const p2prob  = (p2m.win_probability ?? 50).toFixed(1);
        const p1shots = p1m.shots_fired ?? 0;
        const p2shots = p2m.shots_fired ?? 0;
        const p1hits  = p1m.hits ?? 0;
        const p2hits  = p2m.hits ?? 0;
        const p1acc   = (p1m.accuracy ?? 0).toFixed(0);
        const p2acc   = (p2m.accuracy ?? 0).toFixed(0);
        const p1sunk  = p1m.ships_lost ?? p1m.ships_sunk ?? 0;
        const p2sunk  = p2m.ships_lost ?? p2m.ships_sunk ?? 0;
        const total   = p1shots + p2shots;
        const totalHits = p1hits + p2hits;
        const leader  = parseFloat(p1prob) >= parseFloat(p2prob) ? p1name : p2name;
        const trailer = parseFloat(p1prob) >= parseFloat(p2prob) ? p2name : p2name;
        const leadPct = Math.max(parseFloat(p1prob), parseFloat(p2prob)).toFixed(1);
        const trailPct = Math.min(parseFloat(p1prob), parseFloat(p2prob)).toFixed(1);

        const templates = [
            `🚨 BREAKING — ${leader} leads this engagement with a ${leadPct}% win probability, sources confirm`,
            `📡 OUR CORRESPONDENT REPORTS — ${p1name}: ${p1shots} shells fired, ${p1hits} hits (${p1acc}% accuracy) · ${p2name}: ${p2shots} shells, ${p2hits} hits (${p2acc}% accuracy)`,
            `⚡ DEVELOPING — ${total} rounds exchanged so far in this extraordinary AI naval engagement`,
            `💥 BATTLEFIELD ANALYSIS — ${totalHits} confirmed hits out of ${total} shells fired · Accuracy battle heating up`,
            `🚢 FLEET INTELLIGENCE — ${p1name} has neutralised ${p1sunk} vessels · ${p2name} reports ${p2sunk} losses · Battle rages on`,
            `📊 LIVE PROBABILITY — ${p1name}: ${p1prob}%  ·  ${p2name}: ${p2prob}% · Our analysts are watching every move`,
            `🎖️ STRATEGIC UPDATE — ${leader} maintains tactical advantage (${leadPct}%) while ${trailer} fights back at ${trailPct}%`,
            `🔴 LIVE — Sources inside naval command confirm ${p1name} has fired ${p1shots} rounds against ${p2name}'s ${p2shots} · ${leader} pulling ahead`,
        ];

        const idx = Math.floor(this._statCallCount / 2) % templates.length;
        this.push(templates[idx]);
    }

    _render() {
        if (!this.el) return;
        const text = this._messages.join('     ◆     ');
        this.el.textContent = text;
        this.el.style.animation = 'none';
        void this.el.offsetWidth;
        const duration = Math.max(20, text.length * 0.13);
        this.el.style.animation = `tickerScroll ${duration}s linear`;
        this.el.onanimationend = () => {
            if (this._messages.length > 0) this._render();
        };
    }
}

// =============================================================================
// Battle Log — right-side live trace panel
// =============================================================================

class BattleLog {
    constructor() {
        this.feed = document.getElementById('battle-log-feed');
        this._count = 0;
    }

    add(type, icon, text) {
        if (!this.feed) return;

        // Remove placeholder on first real entry
        if (this._count === 0) {
            const placeholder = this.feed.querySelector('.system');
            if (placeholder) placeholder.remove();
        }
        this._count++;

        const entry = document.createElement('div');
        entry.className = `blog-entry ${type} new-flash`;

        const iconEl = document.createElement('span');
        iconEl.className = 'blog-entry-icon';
        iconEl.textContent = icon;

        const textEl = document.createElement('span');
        textEl.className = 'blog-entry-text';
        textEl.textContent = text;

        entry.appendChild(iconEl);
        entry.appendChild(textEl);
        this.feed.appendChild(entry);

        // Remove flash class after animation
        setTimeout(() => entry.classList.remove('new-flash'), 600);

        // Auto-scroll to latest entry
        this.feed.scrollTop = this.feed.scrollHeight;
    }
}

// =============================================================================
// Controls
// =============================================================================

class Controls {
    static setConnectionStatus(status) {
        const dot  = document.getElementById('conn-dot');
        const text = document.getElementById('conn-text');
        if (!dot || !text) return;

        dot.className = 'conn-dot';
        if (status === 'connected') {
            dot.classList.add('connected');
            text.textContent = 'CONNECTED';
        } else if (status === 'error') {
            dot.classList.add('error');
            text.textContent = 'ERROR';
        } else {
            text.textContent = 'OFFLINE';
        }
    }

    static setStatusBar(text, mode = 'idle') {
        const bar     = document.querySelector('.status-bar');
        const textEl  = document.getElementById('status-text');
        const indicator = document.getElementById('status-indicator');

        if (textEl) textEl.textContent = text.toUpperCase();

        if (bar) {
            bar.className = 'status-bar';
            if (mode === 'active')   bar.classList.add('active');
            if (mode === 'finished') bar.classList.add('finished');
        }

        if (indicator) {
            indicator.className = 'status-indicator';
            if (mode === 'active')   indicator.classList.add('active');
            if (mode === 'finished') indicator.classList.add('finished');
        }
    }

    static setTurnDisplay(turnNumber, playerName) {
        const numEl    = document.getElementById('turn-count');
        const nameEl   = document.getElementById('turn-player-name');
        const radar    = document.getElementById('radar-ping');

        if (numEl)  numEl.textContent  = turnNumber || '—';
        if (nameEl) nameEl.textContent = playerName ? `→ ${playerName}` : '';
        if (radar)  radar.classList.toggle('active', !!playerName);
    }

    static setActiveTurn(currentPlayer) {
        const p1Section = document.getElementById('player1-section');
        const p2Section = document.getElementById('player2-section');
        const p1Badge   = document.getElementById('player1-badge');
        const p2Badge   = document.getElementById('player2-badge');

        if (currentPlayer === 'player1') {
            p1Section?.classList.add('active-turn');
            p2Section?.classList.remove('active-turn');
            if (p1Badge) { p1Badge.textContent = 'FIRING'; p1Badge.classList.add('firing'); }
            if (p2Badge) { p2Badge.textContent = 'STANDBY'; p2Badge.classList.remove('firing'); }
        } else if (currentPlayer === 'player2') {
            p2Section?.classList.add('active-turn');
            p1Section?.classList.remove('active-turn');
            if (p2Badge) { p2Badge.textContent = 'FIRING'; p2Badge.classList.add('firing'); }
            if (p1Badge) { p1Badge.textContent = 'STANDBY'; p1Badge.classList.remove('firing'); }
        } else {
            p1Section?.classList.remove('active-turn');
            p2Section?.classList.remove('active-turn');
            if (p1Badge) { p1Badge.textContent = 'STANDBY'; p1Badge.classList.remove('firing'); }
            if (p2Badge) { p2Badge.textContent = 'STANDBY'; p2Badge.classList.remove('firing'); }
        }
    }

    static markShipSunk(playerId, shipName) {
        // playerId is the player whose ship was sunk
        const iconsEl = document.getElementById(`${playerId}-ship-icons`);
        if (!iconsEl) return;
        const icon = iconsEl.querySelector(`[data-ship="${shipName}"]`);
        if (icon) icon.classList.add('sunk');
    }

    static showWinner(winnerName, totalTurns, finalMetrics) {
        const overlay = document.getElementById('winner-overlay');
        const nameEl  = document.getElementById('winner-name');
        const statsEl = document.getElementById('winner-stats');
        const metricsEl = document.getElementById('winner-final-metrics');

        if (nameEl)  nameEl.textContent  = winnerName;
        if (statsEl) statsEl.textContent = `Victory in ${totalTurns} turns`;

        if (metricsEl && finalMetrics) {
            const lines = [];
            const addStats = (label, m) => {
                if (!m) return;
                lines.push(`${label}: ${m.shots_fired ?? 0} shots · ${m.hits ?? 0} hits · ${(m.accuracy ?? 0).toFixed(1)}% accuracy`);
            };
            addStats('Player 1', finalMetrics.player1);
            addStats('Player 2', finalMetrics.player2);
            metricsEl.innerHTML = lines.join('<br>');
        }

        overlay?.classList.add('active');
    }

    static hideWinner() {
        document.getElementById('winner-overlay')?.classList.remove('active');
    }

    static setDeployButtonState(deploying) {
        const btn = document.getElementById('btn-new-game');
        if (btn) btn.disabled = deploying;
    }

    static setEngageButtonState(enabled) {
        const btn = document.getElementById('btn-start');
        if (btn) btn.disabled = !enabled;
    }
}

// =============================================================================
// Main App
// =============================================================================

class LLMBattleshipApp {
    constructor() {
        this.state   = new GameState();
        this.queue   = new AnimationQueue();
        this.wsm     = new WebSocketManager((msg) => this._handleMessage(msg));
        this.ticker  = new Newsfeed();
        this.log     = new BattleLog();
        this.effects = new EffectsEngine();
        this._clockInterval = null;
        this._clockStart    = null;
        this._clockEl       = document.getElementById('battle-clock');
    }

    init() {
        // Render empty boards
        BoardRenderer.render('board1');
        BoardRenderer.render('board2');

        // Button bindings
        document.getElementById('btn-new-game')?.addEventListener('click', () => this._deployFleet());
        document.getElementById('btn-start')?.addEventListener('click',    () => this._startBattle());
        document.getElementById('btn-play-again')?.addEventListener('click', () => {
            Controls.hideWinner();
            this._deployFleet();
        });

        Controls.setStatusBar('AWAITING ORDERS');
        console.log('[LLM Battleship Sim] Frontend initialized');
    }

    // -------------------------------------------------------------------------
    // Battle clock
    // -------------------------------------------------------------------------

    _startClock() {
        this._stopClock();
        this._clockStart = Date.now();
        if (this._clockEl) {
            this._clockEl.classList.add('running');
        }
        this._clockInterval = setInterval(() => {
            const elapsed = Math.floor((Date.now() - this._clockStart) / 1000);
            const mm = String(Math.floor(elapsed / 60)).padStart(2, '0');
            const ss = String(elapsed % 60).padStart(2, '0');
            if (this._clockEl) this._clockEl.textContent = `${mm}:${ss}`;
        }, 1000);
    }

    _stopClock() {
        if (this._clockInterval) {
            clearInterval(this._clockInterval);
            this._clockInterval = null;
        }
        if (this._clockEl) this._clockEl.classList.remove('running');
    }

    // -------------------------------------------------------------------------
    // API: Create game → deploy fleet
    // -------------------------------------------------------------------------

    async _deployFleet() {
        Controls.setDeployButtonState(true);
        Controls.setEngageButtonState(false);
        this.wsm.disconnect();

        const model1Select = document.getElementById('model1');
        const model2Select = document.getElementById('model2');
        const model1 = model1Select?.value;
        const model2 = model2Select?.value;
        const name1  = model1Select?.options[model1Select.selectedIndex]?.text;
        const name2  = model2Select?.options[model2Select.selectedIndex]?.text;

        try {
            const res = await fetch(`${API_BASE}/api/game/new`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    player1_model: model1,
                    player2_model: model2,
                    player1_name:  name1,
                    player2_name:  name2,
                })
            });

            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();

            this.state.reset();
            this.state.gameId  = data.game_id;
            this.state.status  = 'waiting';
            this.state.player1 = { id: 'player1', name: name1, model: model1 };
            this.state.player2 = { id: 'player2', name: name2, model: model2 };

            // Update player headers
            document.getElementById('player1-name').textContent  = name1;
            document.getElementById('player1-model').textContent = model1;
            document.getElementById('player2-name').textContent  = name2;
            document.getElementById('player2-model').textContent = model2;

            // Reset boards & metrics
            BoardRenderer.render('board1');
            BoardRenderer.render('board2');
            MetricsDisplay.reset();
            this._resetFleetIcons();

            Controls.setStatusBar('FLEET DEPLOYED — READY TO ENGAGE', 'idle');
            Controls.setTurnDisplay(null, null);
            Controls.setActiveTurn(null);
            Controls.setEngageButtonState(true);
            Controls.setDeployButtonState(false);

            this.ticker.push(`⚓ Fleets deployed — ${name1} vs ${name2}`);
            this.log.add('system', '⚓', `Fleets deployed — ${name1} vs ${name2}`);
            this.log.add('system', '🛡️', 'Both commanders have positioned their fleets');

        } catch (err) {
            console.error('[App] Deploy fleet failed:', err);
            this.ticker.push(`⚠️ Failed to deploy fleet: ${err.message}`);
            Controls.setDeployButtonState(false);
        }
    }

    // -------------------------------------------------------------------------
    // API: Start game
    // -------------------------------------------------------------------------

    async _startBattle() {
        if (!this.state.gameId) return;
        Controls.setEngageButtonState(false);
        Controls.setDeployButtonState(true);

        // Connect WebSocket before starting
        this.wsm.connect(this.state.gameId);

        try {
            const res = await fetch(`${API_BASE}/api/game/${this.state.gameId}/start`, {
                method: 'POST'
            });

            if (!res.ok) throw new Error(`HTTP ${res.status}`);

            this.state.status = 'playing';
            Controls.setStatusBar('BATTLE IN PROGRESS', 'active');
            this._startClock();
            this.ticker.push('⚔️ Battle commenced! May the best AI win.');
            this.log.add('system', '⚔️', 'Battle commenced — may the best AI win');

        } catch (err) {
            console.error('[App] Start battle failed:', err);
            this.ticker.push(`⚠️ Failed to start battle: ${err.message}`);
            Controls.setEngageButtonState(true);
            Controls.setDeployButtonState(false);
        }
    }

    // -------------------------------------------------------------------------
    // WebSocket message routing
    // -------------------------------------------------------------------------

    _handleMessage(data) {
        console.log('[WS]', data.type, data);

        switch (data.type) {
            case 'game_started':   this._onGameStarted(data);   break;
            case 'move_made':      this._onMoveMade(data);       break;
            case 'metrics_update': this._onMetricsUpdate(data);  break;
            case 'game_over':      this._onGameOver(data);       break;
            case 'error':          this._onError(data);          break;
            case 'api_status':     this._onAPIStatus(data);      break;
            default:
                console.warn('[WS] Unknown message type:', data.type);
        }
    }

    _onGameStarted(data) {
        if (data.player1) {
            document.getElementById('player1-name').textContent  = data.player1.name || 'Player 1';
            document.getElementById('player1-model').textContent = data.player1.model || '';
            this.state.player1 = data.player1;
        }
        if (data.player2) {
            document.getElementById('player2-name').textContent  = data.player2.name || 'Player 2';
            document.getElementById('player2-model').textContent = data.player2.model || '';
            this.state.player2 = data.player2;
        }

        this.state.currentPlayer = data.first_player;
        Controls.setActiveTurn(data.first_player);

        const firstPlayerName = data.first_player === 'player1'
            ? (data.player1?.name || 'Player 1')
            : (data.player2?.name || 'Player 2');

        Controls.setTurnDisplay(0, firstPlayerName);
        // Render spectator ship positions on both boards
        if (data.player1_ships) BoardRenderer.renderShips('board1', data.player1_ships);
        if (data.player2_ships) BoardRenderer.renderShips('board2', data.player2_ships);
        this.ticker.push(`🎯 ${firstPlayerName} fires first!`);

        const p1 = data.player1?.name || 'Player 1';
        const p2 = data.player2?.name || 'Player 2';
        this.log.add('system', '⚓', `${p1} vs ${p2} — battle begins`);
        this.log.add('system', '🎯', `${firstPlayerName} has the first shot`);
    }

    _onMoveMade(data) {
        const { player, row, col, result, ship_name, ship_sunk, next_player, turn_number } = data;

        const targetBoard   = player === 'player1' ? 'board2' : 'board1';
        const attackerBoard = player === 'player1' ? 'board1' : 'board2';
        const defenderId    = player === 'player1' ? 'player2' : 'player1';

        const isSunk = result === 'sunk' || ship_sunk;
        const attackerName = player === 'player1'
            ? (this.state.player1?.name || 'Player 1')
            : (this.state.player2?.name || 'Player 2');
        const colLabel = COL_LABELS[col] || col;
        const rowLabel = ROW_LABELS[row] || (row + 1);

        // Add to battle log IMMEDIATELY — don't wait for animation
        if (isSunk && ship_name) {
            this.log.add('sunk', '💀', `${attackerName} sinks the ${ship_name}!`);
        } else if (result === 'hit') {
            this.log.add('hit', '🔥', `${attackerName} scores a hit at ${colLabel}${rowLabel}`);
        } else {
            this.log.add('miss', '💧', `${attackerName} fires at ${colLabel}${rowLabel} — miss`);
        }

        // Enqueue visual animation separately
        this.queue.enqueue(async (done) => {
            const fromBoardEl = document.getElementById(attackerBoard);
            const fromRect = fromBoardEl?.getBoundingClientRect();
            const from = fromRect
                ? { x: fromRect.left + fromRect.width / 2, y: fromRect.top + fromRect.height / 2 }
                : { x: window.innerWidth / 2, y: window.innerHeight / 2 };

            const to = BoardRenderer.getCellCenter(targetBoard, row, col);

            await this.effects.fireMissile(from.x, from.y, to.x, to.y);

            if (result === 'hit' || result === 'sunk') {
                BoardRenderer.applyHit(targetBoard, row, col, isSunk);
            } else {
                BoardRenderer.applyMiss(targetBoard, row, col);
            }

            if (result === 'hit' || result === 'sunk') {
                await this.effects.explode(to.x, to.y);
            } else {
                await this.effects.splash(to.x, to.y);
            }

            if (isSunk && ship_name) {
                Controls.markShipSunk(defenderId, ship_name);
                if (data.ship_positions) {
                    BoardRenderer.markShipSunk(targetBoard, data.ship_positions);
                }
                this.ticker.push(`💀 ${ship_name} DESTROYED! ${attackerName} scores a kill!`);
            } else if (result === 'hit') {
                this.ticker.push(`🔥 ${attackerName} hits at ${colLabel}${rowLabel}!`);
            } else {
                this.ticker.push(`💧 ${attackerName} misses at ${colLabel}${rowLabel}`);
            }

            this.state.applyMove(player, row, col, result, ship_name, isSunk);
            this.state.currentPlayer = next_player;
            this.state.turnNumber    = turn_number || this.state.turnNumber + 1;

            const nextName = next_player === 'player1'
                ? (this.state.player1?.name || 'Player 1')
                : (this.state.player2?.name || 'Player 2');
            Controls.setTurnDisplay(this.state.turnNumber, nextName);
            Controls.setActiveTurn(next_player);

            done();
        });
    }

    _onMetricsUpdate(data) {
        if (data.player1) MetricsDisplay.update('player1', data.player1);
        if (data.player2) MetricsDisplay.update('player2', data.player2);
        if (data.player1 && data.player2) {
            const p1name = this.state.player1?.name || 'Player 1';
            const p2name = this.state.player2?.name || 'Player 2';
            this.ticker.updateStats(p1name, p2name, data.player1, data.player2);
        }
    }

    _onGameOver(data) {
        this.state.status = 'finished';
        this.wsm.disconnect();
        this._stopClock();

        this.queue.enqueue(async (done) => {
            Controls.setStatusBar(`VICTORY: ${data.winner_name || 'Unknown'}`, 'finished');
            Controls.setActiveTurn(null);
            Controls.setTurnDisplay(null, null);
            Controls.setDeployButtonState(false);

            this.ticker.push(`🏆 ${data.winner_name} wins in ${data.total_turns} turns! ${data.reason || ''}`);
            this.log.add('victory', '🏆', `${data.winner_name} wins in ${data.total_turns} turns!`);
            if (data.reason) this.log.add('system', '📋', data.reason);

            // Short delay then show overlay
            await new Promise(r => setTimeout(r, 1200));
            Controls.showWinner(data.winner_name || 'Winner', data.total_turns, data.final_metrics);

            done();
        });
    }

    _onError(data) {
        console.error('[Game error]', data.message, data.details);
        this.ticker.push(`⚠️ ${data.message}`);
        this.log.add('alert', '⚠️', data.message);
    }

    _onAPIStatus(data) {
        const { player_name, status, model, details, response_time_ms } = data;

        const cfg = {
            connecting: { icon: '🔌', label: 'Connecting to API',    type: 'system' },
            retrying:   { icon: '🔄', label: 'Retrying',             type: 'hit'    },
            success:    { icon: '✅', label: 'Response received',     type: 'system' },
            error:      { icon: '❌', label: 'API error',             type: 'sunk'   },
            fallback:   { icon: '⚠️', label: 'Fallback: random move', type: 'alert'  },
        }[status] || { icon: '📡', label: status, type: 'system' };

        let text = `${player_name} [${model}] — ${cfg.label}`;
        if (response_time_ms) text += ` (${response_time_ms}ms)`;
        if (details && (status === 'error' || status === 'fallback')) text += `: ${details}`;

        this.log.add(cfg.type, cfg.icon, text);
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    _resetFleetIcons() {
        ['player1', 'player2'].forEach(p => {
            const container = document.getElementById(`${p}-ship-icons`);
            if (!container) return;
            container.querySelectorAll('.ship-icon').forEach(icon => {
                icon.classList.remove('sunk');
            });
        });
    }
}

// =============================================================================
// Bootstrap
// =============================================================================

const app = new LLMBattleshipApp();

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => app.init());
} else {
    app.init();
}
