
# --- CONFIG ---
class GameParameters:
    rounds = 1000
    total_players = 100
    players_per_round = 100  # number of participants per round
    players = [f"player_{i}" for i in range(total_players)]
    entry_fee = 20
    security_deposit = 100
    alpha, beta, gamma = 0.5, 0.3, 0.2
    max_contribution = entry_fee + security_deposit
    FAIL_THRESHOLD_FOR_GUARANTEED_PASS = 50
    DECAY_WINDOW = 10  # Number of recent rounds to consider for failure weighting
