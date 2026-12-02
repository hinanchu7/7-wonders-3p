"""V3 with independently fitted Age I and Age II decision weights."""
from bots.strategic_v3 import SearchBot


class OpeningBot(SearchBot):
    def __init__(self, seed, model, use_memory=True):
        super().__init__(seed, model["endgame"], use_memory)
        self.age_weights = model["ages"]

    def choose(self, obs, actions, cards, wonders):
        endgame = self.weights
        self.weights = self.age_weights.get(str(obs["age"]), endgame)
        try:
            return super().choose(obs, actions, cards, wonders)
        finally:
            self.weights = endgame

    def recovery(self, options, obs, cards):
        endgame = self.weights
        self.weights = self.age_weights.get(str(obs["age"]), endgame)
        try:
            return super().recovery(options, obs, cards)
        finally:
            self.weights = endgame


class TrainingOpeningBot(OpeningBot):
    # Use the same terminal scoring but skip the expensive late-game rollouts
    # while screening openings. Final selection uses the full search.
    worlds = 0
