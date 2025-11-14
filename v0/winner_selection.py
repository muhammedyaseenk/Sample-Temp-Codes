import sqlite3
import random
import pandas as pd
from KingMakers.v0.config import GameParameters

# --- Custom Errors ---
class WeightComputationError(Exception):
    pass  # Custom error class, just pass





# --- Functions ---
def compute_participation_weight(participation, max_participation):
    """Compute participation weight for a player."""
    if max_participation <= 0:
        return 1.0  # fallback to neutral weight
    return 1 + (participation / max_participation)


def compute_recent_fail_weight(recent_fails, max_recent):
    """Compute recent fail weight for a player."""
    if max_recent <= 0:
        return 1.0
    if recent_fails is None:
        return 1.0
    return 1 + (recent_fails / max_recent)


def compute_combined_weight(participation, max_part, recent_fails, max_recent, alpha=0.4, beta=0.6):
    """
    Compute combined weight for a player.

    Higher recent fails should reduce weight (so invert fail weight).
    Higher participation increases weight.
    """
    if max_part <= 0:
        max_part = 1
    if max_recent <= 0:
        max_recent = 1

    part_weight = compute_participation_weight(participation, max_part)
    fail_weight = compute_recent_fail_weight(recent_fails, max_recent)

    # Recent fails reduce chances → invert fail_weight influence (1/fail_weight)
    fail_factor = 1 / fail_weight if fail_weight > 0 else 1

    # Combine weights, beta favors participation more, alpha penalizes fail
    combined = alpha * fail_factor + beta * part_weight

    # To avoid zero or negative weights
    return max(combined, 0.01)


def get_winner_and_update_stats(cur: sqlite3.Cursor, participants: list, current_rounds: int = 0) -> str:
    """Determine winner among participants and update stats in DB."""

    DECAY_WINDOW = GameParameters.DECAY_WINDOW
    FAIL_THRESHOLD_FOR_GUARANTEED_PASS = GameParameters.FAIL_THRESHOLD_FOR_GUARANTEED_PASS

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
    """, (current_rounds - DECAY_WINDOW, *participants))
    max_recent_fails = cur.fetchone()[0] or 1

    # Guarantee logic for guaranteed pass if failed many times without passes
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
            """, (p, current_rounds - DECAY_WINDOW))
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
        cur.execute("INSERT OR REPLACE INTO recent_fails (player, round_num, fail) VALUES (?, ?, ?)", (p, current_rounds, fail))
    return winner

