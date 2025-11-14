# Configuration objects (e.g. game settings: entry fee, cooldown, alpha/beta/gamma).
# This is a class that represents the configuration of a game.
from pydantic import BaseModel
class Config:
    def __init__(self, entry_fee, cooldown, alpha, beta, gamma):
        """
        Initializes a Config object with the given parameters.

        Args:
            entry_fee (int): The entry fee for the game.
            cooldown (int): The cooldown period for the game.
            alpha (int): The alpha value for the game.
            beta (int): The beta value for the game.
            gamma (int): The gamma value for the game.
        """
        __slots__ = ('entry_fee', 'cooldown', 'alpha', 'beta', 'gamma')
        self.entry_fee = entry_fee
        self.cooldown = cooldown
        self.alpha = alpha
        self.beta = beta
        self.gamma = gamma

    def __str__(self):
        """
        Returns a string representation of the Config object.

        Returns:
            str: A string containing the entry fee, cooldown, alpha, beta, and gamma values.
        """
        return f"Entry Fee: {self.entry_fee}, Cooldown: {self.cooldown}, Alpha: {self.alpha}, Beta: {self.beta}, Gamma: {self.gamma}"

class GameConfig(BaseModel):
    entry_fee: float
    security_deposit: float
    cooldown: int
    alpha: int
    beta: int
    gamma: int
    max_players: int
    min_players: int
    max_rounds: int
    min_rounds: int

