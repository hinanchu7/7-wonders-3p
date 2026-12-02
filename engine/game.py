"""Reference game engine for the second-edition three-player base game.

Use Game(seed=...), legal_actions(seat), and submit_turn({seat: Action}).
Discard-recovery decisions are explicit: inspect pending_recovery, then call
resolve_recovery(card_id), or resolve_recovery(None) when no legal card exists.
The engine is authoritative; observations intentionally omit other hands.
"""
import json
import random
from pathlib import Path
from .player import Player
from .actions import legal_actions
from .scoring import final_results

DATA = Path(__file__).resolve().parent.parent / 'data'

class Game:
    def __init__(self, seed=None, wonders=None):
        self.rng = random.Random(seed)
        card_data = json.loads((DATA / 'cards.json').read_text(encoding='utf-8'))
        wonder_data = json.loads((DATA / 'wonders.json').read_text(encoding='utf-8'))
        self.cards = {c['id']: c for c in card_data['cards']}
        self.wonders = {w['id']: w for w in wonder_data['wonders']}
        if wonders is None:
            wonders = [(w, self.rng.choice(('A', 'B'))) for w in self.rng.sample(list(self.wonders), 3)]
        if len(wonders) != 3 or len({w for w, _ in wonders}) != 3:
            raise ValueError('Choose three distinct wonder boards')
        if any(w not in self.wonders or side not in ('A', 'B') for w, side in wonders):
            raise ValueError('Invalid wonder or side')
        self.players = [Player(i, w, side) for i, (w, side) in enumerate(wonders)]
        self.age = 1
        self.turn = 1
        self.phase = 'normal'
        self.discard = []
        self.pending_recovery = []
        self._after_recovery = None
        self._last_cards = {}
        self._deal()

    def _deal(self):
        deck = [c['id'] for c in self.cards.values() if c['age'] == self.age and c['color'] != 'purple']
        if self.age == 3:
            deck += self.rng.sample([c['id'] for c in self.cards.values() if c['color'] == 'purple'], 5)
        self.rng.shuffle(deck)
        for i, player in enumerate(self.players): player.hand = deck[7*i:7*i+7]

    def next_stage(self, seat):
        p = self.players[seat]
        stages = self.wonders[p.wonder_id]['sides'][p.side]['stages']
        return stages[p.stages_built] if p.stages_built < len(stages) else None

    def effects_with_sources(self, seat):
        p = self.players[seat]
        for card_id in p.buildings:
            card = self.cards[card_id]
            for effect in card['effects']: yield card['color'], effect
        for stage in self.wonders[p.wonder_id]['sides'][p.side]['stages'][:p.stages_built]:
            for effect in stage['effects']: yield 'wonder', effect

    def player_effects(self, seat):
        return [e for _, e in self.effects_with_sources(seat)]

    def production(self, seat, trade_only=False):
        p = self.players[seat]
        sources = [[self.wonders[p.wonder_id]['starting_resource']]]
        for effect in self.player_effects(seat):
            if trade_only and not effect.get('tradable', False): continue
            if effect['type'] == 'production':
                for resource, n in effect['resources'].items(): sources.extend([[resource] for _ in range(n)])
            elif effect['type'] == 'choice_production':
                sources.extend([effect['choices']] * effect['amount'])
        return sources

    def scope_seats(self, seat, scope):
        if scope == 'self': return [seat]
        if scope == 'neighbors': return [(seat + 1) % 3, (seat - 1) % 3]
        if scope == 'self_and_neighbors': return [seat, (seat + 1) % 3, (seat - 1) % 3]
        raise ValueError(scope)

    def free_options(self, seat, card, final_card):
        p = self.players[seat]
        result = []
        for e in self.player_effects(seat):
            if e['type'] != 'free_construction': continue
            scope = e['scope']
            if scope == 'first_card_per_color' and f'color:{card["color"]}' not in p.free_uses:
                result.append(scope)
            elif scope == 'first_card_per_age' and f'age:{self.age}' not in p.free_uses:
                result.append(scope)
            elif scope == 'last_card_per_age' and final_card and f'last:{self.age}' not in p.free_uses:
                result.append(scope)
        return result

    def legal_actions(self, seat):
        if self.pending_recovery: raise ValueError('Resolve discard recovery first')
        if self.phase == 'finished': return []
        if self.phase == 'extra' and seat not in self._last_cards: return []
        return legal_actions(self, seat, final_card=self.phase == 'extra' or self.turn == 6)

    def _activate(self, seat, effects):
        p = self.players[seat]
        for e in effects:
            kind = e['type']
            if kind == 'coins': p.coins += e['amount']
            elif kind == 'coins_per_card':
                p.coins += e['amount_per_card'] * sum(self.cards[c]['color'] == e['color'] for i in self.scope_seats(seat, e['scope']) for c in self.players[i].buildings)
            elif kind == 'coins_per_wonder_stage':
                p.coins += e['amount_per_stage'] * sum(self.players[i].stages_built for i in self.scope_seats(seat, e['scope']))
            elif kind == 'construct_from_discard_free': self.pending_recovery.append(seat)

    def submit_turn(self, actions):
        if self.phase not in ('normal', 'extra') or self.pending_recovery:
            raise ValueError('Cannot submit actions in the current phase')
        active = set(range(3)) if self.phase == 'normal' else set(self._last_cards)
        if set(actions) != active: raise ValueError('One action required from each active player')
        for seat, action in actions.items():
            if action not in self.legal_actions(seat): raise ValueError(f'Illegal action for player {seat}: {action}')
        activated = []
        for seat in sorted(active):
            action = actions[seat]; p = self.players[seat]; payment = action.payment
            p.coins -= payment.bank + payment.left + payment.right
            self.players[(seat+1)%3].coins += payment.left
            self.players[(seat-1)%3].coins += payment.right
            p.hand.remove(action.card_id)
            if action.kind == 'sell':
                self.discard.append(action.card_id); p.coins += 3
            elif action.kind == 'wonder':
                stage = self.next_stage(seat); p.buried.append(action.card_id)
                activated.append((seat, stage['effects']))
            else:
                card = self.cards[action.card_id]; p.buildings.append(action.card_id)
                for effect in self.player_effects(seat):
                    if effect['type'] != 'free_construction': continue
                    if effect['scope'] == 'first_card_per_color': p.free_uses.add(f'color:{card["color"]}')
                    if effect['scope'] == 'first_card_per_age': p.free_uses.add(f'age:{self.age}')
                    if effect['scope'] == 'last_card_per_age' and (self.turn == 6 or self.phase == 'extra'):
                        p.free_uses.add(f'last:{self.age}')
                activated.append((seat, card['effects']))
        if self.phase == 'normal' and self.turn == 6:
            for seat, p in enumerate(self.players):
                last = p.hand.pop()
                if any(e['type'] == 'play_last_card' for e in self.player_effects(seat)):
                    self._last_cards[seat] = last
                else: self.discard.append(last)
        for seat, effects in activated: self._activate(seat, effects)
        self._after_recovery = self._advance
        if not self.pending_recovery: self._advance()

    def recovery_options(self):
        if not self.pending_recovery: return []
        seat = self.pending_recovery[0]
        names = {self.cards[c]['name'] for c in self.players[seat].buildings}
        return [c for c in self.discard if self.cards[c]['name'] not in names]

    def resolve_recovery(self, card_id):
        if not self.pending_recovery: raise ValueError('No pending discard recovery')
        options = self.recovery_options()
        if card_id not in options and (card_id is not None or options):
            raise ValueError('Choose a legal discard card, or None only if there are none')
        seat = self.pending_recovery.pop(0)
        if card_id is not None:
            self.discard.remove(card_id); self.players[seat].buildings.append(card_id)
            self._activate(seat, self.cards[card_id]['effects'])
        if not self.pending_recovery: self._after_recovery()

    def _advance(self):
        if self.phase == 'extra':
            self._last_cards.clear(); self._end_age(); return
        if self.turn == 6:
            if self._last_cards:
                self.phase = 'extra'
                for seat, card in self._last_cards.items(): self.players[seat].hand = [card]
            else: self._end_age()
            return
        old = [p.hand for p in self.players]
        for seat in range(3):
            source = (seat - 1) % 3 if self.age in (1, 3) else (seat + 1) % 3
            self.players[seat].hand = old[source]
        self.turn += 1

    def _end_age(self):
        strengths = [sum(e['amount'] for e in self.player_effects(i) if e['type'] == 'shields') for i in range(3)]
        for i, p in enumerate(self.players):
            for other in ((i+1)%3, (i-1)%3):
                if strengths[i] > strengths[other]: p.military_tokens.append((1,3,5)[self.age-1])
                elif strengths[i] < strengths[other]: p.military_tokens.append(-1)
        if self.age == 3: self.phase = 'finished'; return
        self.age += 1; self.turn = 1; self.phase = 'normal'; self._deal()

    def observe(self, seat):
        """Return only public state and the requesting player's own hand."""
        return {'age': self.age, 'turn': self.turn, 'phase': self.phase, 'seat': seat,
                'hand': list(self.players[seat].hand), 'discard_count': len(self.discard),
                'players': [{'seat': p.seat, 'wonder_id': p.wonder_id, 'side': p.side,
                             'coins': p.coins, 'buildings': list(p.buildings),
                             'free_uses': sorted(p.free_uses), 'stages_built': p.stages_built, 'military_tokens': list(p.military_tokens)} for p in self.players]}

    def results(self):
        if self.phase != 'finished': raise ValueError('Game is not finished')
        return final_results(self)


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Run a random three-player reference game')
    parser.add_argument('--seed', type=int, default=0)
    args = parser.parse_args()
    game = Game(seed=args.seed)
    while game.phase != 'finished':
        if game.pending_recovery:
            options = game.recovery_options(); game.resolve_recovery(game.rng.choice(options) if options else None)
        else:
            active = range(3) if game.phase == 'normal' else game._last_cards
            game.submit_turn({seat: game.rng.choice(game.legal_actions(seat)) for seat in active})
    print(json.dumps(game.results(), indent=2))

if __name__ == '__main__': main()
