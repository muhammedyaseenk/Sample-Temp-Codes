

# select the winner of the game based on players' scores
def select_winner(players):
    if not players:
        return None

    # Find the player with the highest score
    winner = max(players, key=lambda player: player.score)
    return winner


def start_new_round(game):
    # Reset necessary game state for a new round
    game.current_round += 1
    game.reset_player_states()
    game.deal_new_cards()
    game.update_game_status("New round started")




import sqlite3
import random
import pandas as pd

# --- CONFIG ---
rounds = 1000
total_players = 180
players_per_round = 100  # number of participants per round
players = [f"player_{i}" for i in range(total_players)]
entry_fee = 20
security_deposit = 100
alpha, beta, gamma = 0.5, 0.3, 0.2
max_contribution = entry_fee + security_deposit
FAIL_THRESHOLD_FOR_GUARANTEED_PASS = 50
DECAY_WINDOW = 10  # Number of recent rounds to consider for failure weighting

# --- Functions ---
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
    contribution_term = gamma * (total_contribution / (100 * N * max_contribution))
    return round(1 + fail_term - pass_term + contribution_term, 3)

# --- Setup SQLite ---
conn = sqlite3.connect(":memory:")
cur = conn.cursor()

# Create tables
cur.execute("""
CREATE TABLE players (
    player TEXT PRIMARY KEY,
    total_pass INTEGER DEFAULT 0,
    total_fail INTEGER DEFAULT 0,
    participation INTEGER DEFAULT 0
)
""")

cur.execute("""
CREATE TABLE recent_fails (
    player TEXT,
    round_num INTEGER,
    fail INTEGER,
    PRIMARY KEY(player, round_num)
)
""")

cur.executemany("INSERT INTO players (player) VALUES (?)", [(p,) for p in players])
conn.commit()

# --- Simulation ---
for r in range(1, rounds + 1):
    # --- Randomly select participants ---
    participants = random.sample(players, players_per_round)

    # Max participation among all players (needed for weight)
    cur.execute("SELECT MAX(participation) FROM players")
    max_participation = cur.fetchone()[0] or 1

    # Max recent fails among participants
    cur.execute(f"""
        SELECT MAX(recent_sum) FROM (
            SELECT SUM(fail) AS recent_sum FROM recent_fails
            WHERE round_num > ?
            AND player IN ({','.join('?' for _ in participants)})
            GROUP BY player
        )
    """, (r - DECAY_WINDOW, *participants))
    max_recent_fails = cur.fetchone()[0] or 1

    # Guarantee logic
    cur.execute(f"""
        SELECT player FROM players 
        WHERE total_fail >= ? AND total_pass = 0
        AND player IN ({','.join('?' for _ in participants)})
        LIMIT 1
    """, (FAIL_THRESHOLD_FOR_GUARANTEED_PASS, *participants))
    row = cur.fetchone()
    guaranteed_pass = row[0] if row else None

    if guaranteed_pass:
        winner = guaranteed_pass
    else:
        player_weights = []
        for p in participants:
            cur.execute("SELECT participation FROM players WHERE player=?", (p,))
            participation = cur.fetchone()[0]

            cur.execute("""
                SELECT SUM(fail) FROM recent_fails 
                WHERE player=? AND round_num > ?
            """, (p, r - DECAY_WINDOW))
            recent_fails = cur.fetchone()[0] or 0

            w = compute_combined_weight(participation, max_participation, recent_fails, max_recent_fails)
            player_weights.append((p, w))

        # Choose winner based on weights
        winner = random.choices(
            [pw[0] for pw in player_weights],
            weights=[pw[1] for pw in player_weights],
            k=1
        )[0]

    # --- Update stats only for participants ---
    for p in participants:
        cur.execute("UPDATE players SET participation = participation + 1 WHERE player=?", (p,))
        fail = 0 if p == winner else 1
        if fail:
            cur.execute("UPDATE players SET total_fail = total_fail + 1 WHERE player=?", (p,))
        else:
            cur.execute("UPDATE players SET total_pass = total_pass + 1 WHERE player=?", (p,))
        cur.execute("INSERT OR REPLACE INTO recent_fails (player, round_num, fail) VALUES (?, ?, ?)", (p, r, fail))

conn.commit()

# --- Build summary ---
df_summary = pd.read_sql_query("SELECT * FROM players ORDER BY total_pass DESC", conn)
total_fails = df_summary['total_fail'].sum()
total_passes = df_summary['total_pass'].sum()
total_contribution = players_per_round * max_contribution * rounds  # only participants contribute

factor = compute_factor_next(alpha, beta, gamma, total_fails, total_passes, total_contribution, max_contribution, total_players)

print("\n🎯 Final Prize Factor:", factor)
print("\n📊 Player Summary (Top 10 by Passes):")
print(df_summary.head(10))
