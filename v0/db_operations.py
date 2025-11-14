import sqlite3
from KingMakers.v0.config import GameParameters


# --- Setup SQLite ---
class SetupSQLite:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        # conn.close()

        # self.conn = sqlite3.connect("game.db")  # Instead of ":memory:" use presistent DB in production

        self.cur = self.conn.cursor()

        # Create tables
        self.cur.execute("""
        CREATE TABLE IF NOT EXISTS players (
            player TEXT PRIMARY KEY,
            total_pass INTEGER DEFAULT 0,
            total_fail INTEGER DEFAULT 0,
            participation INTEGER DEFAULT 0
        )
        """)

        self.cur.execute("""
        CREATE TABLE IF NOT EXISTS recent_fails (
            player TEXT,
            round_num INTEGER,
            fail INTEGER,
            PRIMARY KEY(player, round_num)
        )
        """)

        # Insert players
        self.cur.executemany("INSERT INTO players (player) VALUES (?)", [(p,) for p in GameParameters.players])
        
        self.conn.commit()


def get_current_round_for_participants(cur: sqlite3.Cursor, participants: list) -> int:
    """
    Compute the current round number based on the maximum of (total_pass + total_fail)
    among the given participants.
    """
    if not participants:
        return 0  # No participants, return 0 as default

    query = f"""
        SELECT MAX(total_pass + total_fail) FROM players
        WHERE player IN ({','.join('?' for _ in participants)})
    """
    cur.execute(query, participants)
    result = cur.fetchone()[0]
    return result or 0