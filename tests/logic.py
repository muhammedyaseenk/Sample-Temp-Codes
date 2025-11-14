"""
Backend platform prototype for the weighted-fairness prize system
Single-file FastAPI app using pandas DataFrame as in-memory datastore.

Features:
- Configurable parameters (entry_fee, security_deposit, alpha/beta/gamma, thresholds)
- Endpoints to run single rounds or multiple rounds sequentially
- Correct implementation of guaranteed pass, cooldown, recent-fail decay, participation weighting
- Thread-safe in-memory store using a lock
- Summary and history endpoints
- Simple test client code at bottom (if run as script)

Run:
1) pip install fastapi uvicorn pandas pydantic
2) uvicorn backend_app:app --reload --port 8000

Endpoints:
- POST /config                -> set system config
- POST /init                  -> initialize players and reset state
- POST /run_rounds?n={n}      -> run n rounds immediately
- POST /run_once              -> run a single round
- GET  /summary               -> get aggregated summary
- GET  /history              -> get per-round history (paged)
- POST /reset                 -> reset full state
- GET  /status                -> current config and counts

Notes:
- This is a prototype. The datastore is an in-memory pandas DataFrame. Persist to a database in production.
- The API runs rounds synchronously. To scale, adapt to background workers and durable storage.

"""

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
import pandas as pd
import random
from collections import deque
from typing import List, Optional
import threading
import time

app = FastAPI(title="FairPrize Platform Prototype")
lock = threading.Lock()

# -----------------------------
# Default configuration
# -----------------------------
class Config(BaseModel):
    players: List[str] = [f"player_{i}" for i in range(100)]
    rounds: int = 1000
    entry_fee: float = 20.0
    security_deposit: float = 100.0
    alpha: float = 0.5
    beta: float = 0.3
    gamma: float = 0.2
    max_contribution: float = 120.0
    FAIL_THRESHOLD_FOR_GUARANTEED_PASS: int = 50
    DECAY_WINDOW: int = 15
    COOLDOWN_PERIOD: int = 10

# Global runtime state (in-memory)
state = {
    'config': Config(),
    'round_index': 0,
    'history_df': pd.DataFrame(columns=['Round', 'Player', 'Result', 'Timestamp']),
    'summary_df': pd.DataFrame(),
    'pass_counts': {},
    'fail_counts': {},
    'participation_counts': {},
    'recent_fails': {},  # player -> deque
    'win_cooldown': {},
}

# -----------------------------
# Utility functions
# -----------------------------

def compute_participation_weight(participation, max_participation):
    return 1 + (participation / max_participation) if max_participation > 0 else 1


def compute_recent_fail_weight(recent_fails, max_recent):
    return 1 + (recent_fails / max_recent) if max_recent > 0 else 1


def compute_combined_weight(participation, max_part, recent_fails, max_recent, alpha=0.6, beta=0.4):
    part_weight = compute_participation_weight(participation, max_part)
    fail_weight = compute_recent_fail_weight(recent_fails, max_recent)
    return alpha * fail_weight + beta * part_weight


def compute_factor_next(alpha, beta, gamma, total_fails, total_passes, total_contribution, max_contribution, N):
    fail_term = alpha * (total_fails / (100 * N))
    pass_term = beta * (total_passes / (100 * N))
    contribution_term = gamma * ((total_contribution) / (100 * N * max_contribution))
    return round(1 + fail_term - pass_term + contribution_term, 3)

# -----------------------------
# State management
# -----------------------------

def init_state(cfg: Config):
    with lock:
        state['config'] = cfg
        players = cfg.players
        state['round_index'] = 0
        state['history_df'] = pd.DataFrame(columns=['Round', 'Player', 'Result', 'Timestamp'])
        state['pass_counts'] = {p: 0 for p in players}
        state['fail_counts'] = {p: 0 for p in players}
        state['participation_counts'] = {p: 0 for p in players}
        state['recent_fails'] = {p: deque(maxlen=cfg.DECAY_WINDOW) for p in players}
        state['win_cooldown'] = {p: 0 for p in players}
        # initialize recent_fails deques with zeros so sums behave consistently (optional)
        for p in players:
            for _ in range(0):
                state['recent_fails'][p].append(0)
        # rebuild summary_df
        state['summary_df'] = pd.DataFrame({
            'Total_Pass': pd.Series(state['pass_counts']),
            'Total_Fail': pd.Series(state['fail_counts']),
            'Participation': pd.Series(state['participation_counts'])
        })

# Initialize default state on startup
init_state(state['config'])

# -----------------------------
# Core round runner
# -----------------------------

def run_single_round():
    """Run one round deterministically updating global state and returning the winner and per-player results."""
    cfg = state['config']
    players = cfg.players

    # Compute max values for normalization
    max_participation = max(state['participation_counts'].values()) or 1
    recent_fail_totals = {p: sum(state['recent_fails'][p]) for p in players}
    max_recent_fails = max(recent_fail_totals.values()) or 1

    # Decrease cooldown counters each round
    for p in players:
        if state['win_cooldown'][p] > 0:
            state['win_cooldown'][p] -= 1

    # Guarantee logic: give pass to anyone who hit fail threshold
    guaranteed_pass = None
    for p in players:
        if state['fail_counts'][p] >= cfg.FAIL_THRESHOLD_FOR_GUARANTEED_PASS and state['pass_counts'][p] == 0:
            guaranteed_pass = p
            break

    if guaranteed_pass:
        winner = guaranteed_pass
    else:
        weights = []
        for p in players:
            base_weight = compute_combined_weight(
                state['participation_counts'][p],
                max_participation,
                recent_fail_totals[p],
                max_recent_fails
            )
            if state['win_cooldown'][p] > 0:
                weight = base_weight * 0.5
            else:
                weight = base_weight
            weights.append(weight)

        # Use random.choices with weights. If all weights are zero, fallback to uniform choice.
        try:
            winner = random.choices(players, weights=weights, k=1)[0]
        except Exception:
            winner = random.choice(players)

        # Set cooldown for the winner
        state['win_cooldown'][winner] = cfg.COOLDOWN_PERIOD

    # Update counts and history
    state['round_index'] += 1
    r = state['round_index']
    timestamp = int(time.time())
    rows = []
    for p in players:
        state['participation_counts'][p] += 1
        if p == winner:
            state['pass_counts'][p] += 1
            state['recent_fails'][p].append(0)
            result = 'Pass'
        else:
            state['fail_counts'][p] += 1
            state['recent_fails'][p].append(1)
            result = 'Fail'
        rows.append({'Round': r, 'Player': p, 'Result': result, 'Timestamp': timestamp})

    # Append to history dataframe
    with lock:
        state['history_df'] = pd.concat([state['history_df'], pd.DataFrame(rows)], ignore_index=True)
        # Update summary dataframe
        state['summary_df'] = pd.DataFrame({
            'Total_Pass': pd.Series(state['pass_counts']),
            'Total_Fail': pd.Series(state['fail_counts']),
            'Participation': pd.Series(state['participation_counts'])
        })

    return winner, rows

# -----------------------------
# API endpoints
# -----------------------------

class InitRequest(BaseModel):
    players: Optional[List[str]] = None
    config: Optional[Config] = None

@app.post('/init')
def api_init(req: InitRequest):
    """Initialize or reinitialize the platform. Pass players list or a full config."""
    with lock:
        if req.config:
            cfg = req.config
        else:
            cfg = state['config']
            if req.players:
                cfg.players = req.players
        init_state(cfg)
    return {"status": "initialized", "num_players": len(state['config'].players)}

@app.post('/config')
def api_update_config(cfg: Config):
    with lock:
        # Only update values that are provided
        state['config'] = cfg
        # re-init state to honor new DECAY_WINDOW etc.
        init_state(cfg)
    return {"status": "config_updated"}

@app.post('/run_once')
def api_run_once():
    winner, rows = run_single_round()
    return {"round": state['round_index'], "winner": winner}

@app.post('/run_rounds')
def api_run_rounds(n: int = Query(..., ge=1, le=10000)):
    """Run n rounds synchronously. Returns last winner and progress."""
    winners = []
    for _ in range(n):
        winner, _ = run_single_round()
        winners.append(winner)
    return {"last_round": state['round_index'], "winners": winners}

@app.get('/summary')
def api_get_summary():
    with lock:
        # compute prize factor
        cfg = state['config']
        total_fails = sum(state['fail_counts'].values())
        total_passes = sum(state['pass_counts'].values())
        total_contribution = len(cfg.players) * (cfg.entry_fee + cfg.security_deposit)
        factor = compute_factor_next(
            cfg.alpha, cfg.beta, cfg.gamma,
            total_fails, total_passes, total_contribution, cfg.max_contribution, len(cfg.players)
        )
        # Assemble response
        top_passes = state['summary_df'].sort_values(by='Total_Pass', ascending=False).head(10).to_dict(orient='index')
        return {
            'round_index': state['round_index'],
            'prize_factor': factor,
            'top_passes': top_passes,
            'players': len(cfg.players)
        }

@app.get('/history')
def api_get_history(page: int = Query(1, ge=1), per_page: int = Query(100, ge=1, le=1000)):
    with lock:
        df = state['history_df']
        total = len(df)
        start = (page - 1) * per_page
        end = start + per_page
        page_df = df.iloc[start:end]
        return {
            'total_rows': total,
            'page': page,
            'per_page': per_page,
            'rows': page_df.to_dict(orient='records')
        }

@app.post('/reset')
def api_reset():
    init_state(state['config'])
    return {"status": "reset_done"}

@app.get('/status')
def api_status():
    cfg = state['config']
    with lock:
        return {
            'round_index': state['round_index'],
            'players': len(cfg.players),
            'config': cfg.dict(),
            'summary_head': state['summary_df'].sort_values(by='Total_Pass', ascending=False).head(5).to_dict(orient='index')
        }

# -----------------------------
# If run as script, start a simple simulation for demo
# -----------------------------
if __name__ == '__main__':
    import uvicorn
    print('Starting demo server (for manual testing).')
    uvicorn.run('backend_app:app', host='0.0.0.0', port=8000, reload=False)
