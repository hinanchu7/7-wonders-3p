"""Player state. Card and wonder definitions live in data/*.json."""
from dataclasses import dataclass, field

@dataclass
class Player:
    seat: int
    wonder_id: str
    side: str
    coins: int = 3
    hand: list[str] = field(default_factory=list)
    buildings: list[str] = field(default_factory=list)
    buried: list[str] = field(default_factory=list)
    military_tokens: list[int] = field(default_factory=list)
    free_uses: set[str] = field(default_factory=set)

    @property
    def stages_built(self):
        return len(self.buried)
