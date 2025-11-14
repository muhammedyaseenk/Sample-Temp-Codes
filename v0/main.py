from KingMakers.v0.winner_selection import GameParameters, SetupSQLite, get_winner_and_update_stats
import random
from KingMakers.v0.db_operations import get_current_round_for_participants

# --- Main Example usage ---
if __name__ == "__main__":
    # random.seed(42)  # for reproducible results

    ParametersConfig = GameParameters()
    SQLiteSetup = SetupSQLite()
    conn = SQLiteSetup.conn
    cur = SQLiteSetup.cur

    for round_num in range(1, ParametersConfig.rounds + 1):
        current_rounds = get_current_round_for_participants(SQLiteSetup.cur, participants)

        # Pick random participants every round
        participants = random.sample(ParametersConfig.players, ParametersConfig.players_per_round)
        winner_selected = get_winner_and_update_stats(cur, participants, current_rounds=round_num)

    # Example: Query summary stats after all rounds
    cur.execute("SELECT player, total_pass, total_fail, participation FROM players ORDER BY total_fail DESC LIMIT 5")
    top_players = cur.fetchall()
    print("Top 5 players by wins and stats:")
    for player, total_pass, total_fail, participation in top_players:
        print(f"{player}: Wins={total_pass}, Fails={total_fail}, Participation={participation}")
