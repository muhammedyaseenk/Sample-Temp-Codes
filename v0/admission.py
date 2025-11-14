import sqlite3
import random
from datetime import datetime

# --- Setup SQLite connection ---
conn = sqlite3.connect(":memory:")  # Use "members.db" for persistent storage
cur = conn.cursor()

# --- Create detailed members table ---
cur.execute("""
CREATE TABLE IF NOT EXISTS members (
    member_id INTEGER PRIMARY KEY AUTOINCREMENT,
    member_name TEXT NOT NULL,
    phone_number TEXT,
    amount REAL DEFAULT 0,
    security_deposit REAL DEFAULT 0,
    token TEXT,
    active_round INTEGER DEFAULT 0,
    total_pass INTEGER DEFAULT 0,
    total_fail INTEGER DEFAULT 0,
    price REAL DEFAULT 0,
    joined_date TEXT DEFAULT CURRENT_TIMESTAMP
)
""")
conn.commit()

# --- Functions ---
def add_member(cur, member_name, phone_number=None, amount=0, security_deposit=0, token=None,
               active_round=0, total_pass=0, total_fail=0):
    """Add a member with a random price."""
    price = round(random.uniform(10, 100), 2)
    cur.execute("""
        INSERT INTO members (
            member_name, phone_number, amount, security_deposit, token,
            active_round, total_pass, total_fail, price
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (member_name, phone_number, amount, security_deposit, token,
          active_round, total_pass, total_fail, price))
    conn.commit()
    print(f"Added member '{member_name}' with price: {price}")

def get_members(cur):
    """Fetch all members."""
    cur.execute("SELECT * FROM members")
    return cur.fetchall()

# --- Enroll members class ---
class Enrollmemmbers:
    """Class to enroll members into a round."""
    def __init__(self, members):
        self.members = members

    def check_membership(self, member):
        return member in self.members
    
    def get_members(self):
        return self.members
    
    def check_token_validity(self, token):
        #  if they purchased token, check if valid and not completed the round they purchased for the participation , if any of the round participation is purchased then valid else invalid
        return True  # placeholder

    def enroll_members(self, members):
        self.members = members

# --- Example usage ---
members_list = ["Alice", "Bob", "Charlie"]
enroller = Enrollmemmbers(members_list)

for member in enroller.get_members():
    add_member(cur, member)  # Add with random price

# --- Query all members ---
members = get_members(cur)
for m in members:
    print(m)
