"""Actions and exhaustive legal payment allocations."""
from dataclasses import dataclass

COMMON = {'wood', 'stone', 'ore', 'clay'}

@dataclass(frozen=True)
class Payment:
    bank: int = 0
    left: int = 0
    right: int = 0
    method: str = 'normal'

@dataclass(frozen=True)
class Action:
    card_id: str
    kind: str  # build, wonder, sell
    payment: Payment = Payment()

def payment_options(game, seat, cost):
    player = game.players[seat]
    bank = cost['coins']
    required = [resource for resource, count in cost['resources'].items() for _ in range(count)]
    if bank > player.coins:
        return []
    sources = []
    for owner, direction in ((seat, 'self'), ((seat + 1) % 3, 'left'), ((seat - 1) % 3, 'right')):
        for choices in game.production(owner, trade_only=direction != 'self'):
            sources.append((direction, choices))
    discounts = [e for e in game.player_effects(seat) if e['type'] == 'trade_discount']
    result = set()
    def search(i, used, left, right):
        if bank + left + right > player.coins:
            return
        if i == len(required):
            result.add(Payment(bank, left, right))
            return
        resource = required[i]
        for n, (direction, choices) in enumerate(sources):
            if n in used or resource not in choices:
                continue
            price = 0
            if direction != 'self':
                group = 'common' if resource in COMMON else 'rare'
                price = min([2] + [e['price_per_resource'] for e in discounts
                                   if e['resource_group'] == group and e['neighbor'] in (direction, 'both')])
            search(i + 1, used | {n}, left + (price if direction == 'left' else 0),
                   right + (price if direction == 'right' else 0))
    search(0, set(), 0, 0)
    return sorted(result, key=lambda p: (p.bank + p.left + p.right, p.left, p.right))

def legal_actions(game, seat, final_card=False):
    player = game.players[seat]
    actions = []
    stage = game.next_stage(seat)
    for card_id in player.hand:
        card = game.cards[card_id]
        actions.append(Action(card_id, 'sell'))
        if stage:
            actions.extend(Action(card_id, 'wonder', p) for p in payment_options(game, seat, stage['cost']))
        if any(game.cards[c]['name'] == card['name'] for c in player.buildings):
            continue
        free = game.free_options(seat, card, final_card)
        if free:
            actions.extend(Action(card_id, 'build', Payment(method=scope)) for scope in free)
        else:
            actions.extend(Action(card_id, 'build', p) for p in payment_options(game, seat, card['cost']))
            if any(card_id in game.cards[c]['chains_to'] for c in player.buildings):
                actions.append(Action(card_id, 'build', Payment(method='chain')))
    return actions
