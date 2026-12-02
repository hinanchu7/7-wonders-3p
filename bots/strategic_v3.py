"""Observation-only third-age search with a frozen V2 opening policy."""
import copy

from bots.strategic import StrategicBot
from engine.actions import Action
from engine.game import Game
from engine.player import Player


class CalibratedBot(StrategicBot):
    def choose(self, obs, actions, cards, wonders):
        self.wonders = wonders
        return super().choose(obs, actions, cards, wonders)

    def value(self, obs, action, cards, wonders):
        value = super().value(obs, action, cards, wonders)
        if action.kind != 'build':
            return value
        player = obs['players'][obs['seat']]
        stages = player['stages_built']
        for effect in cards[action.card_id]['effects']:
            scope = effect.get('scope', 'self')
            kind = effect['type']
            if kind in ('points_per_wonder_stage', 'coins_per_wonder_stage'):
                if scope == 'self':
                    targets = [player]
                elif scope == 'neighbors':
                    targets = [p for p in obs['players'] if p['seat'] != obs['seat']]
                else:
                    targets = obs['players']
                weight = 'points' if kind.startswith('points') else 'coins'
                stage_delta = sum(p['stages_built'] for p in targets) - (stages + 1)
                value += stage_delta * effect['amount_per_stage'] * self.weights[weight]
            elif kind == 'points_if_wonder_complete':
                total = len(wonders[player['wonder_id']]['sides'][player['side']]['stages'])
                value += ((effect['amount'] if stages == total else 0)
                          - (4 if stages >= 2 else 1)) * self.weights['points']
        return value

    def recovery(self, options, obs, cards):
        if not options:
            return None
        ctx = self.context(obs, cards, self.wonders)
        def value(cid):
            action = Action(cid, 'build')
            return (self.value(obs, action, cards, self.wonders)
                    + self.strategy_value(obs, action, cards, self.wonders, ctx))
        return max(options, key=value)


class SearchBot(CalibratedBot):
    worlds = 3

    def choose(self, obs, actions, cards, wonders):
        fallback = super().choose(obs, actions, cards, wonders)
        chosen = fallback
        if obs['age'] == 3 and obs['phase'] == 'normal' and obs['turn'] >= 4:
            ranked = sorted(zip(actions, self.last_decision['options']),
                            key=lambda item: -item[1]['total'])
            # Retain the strongest of each action type and the top two overall.
            candidates = list(dict.fromkeys([fallback, ranked[0][0], ranked[1][0]] +
                [next(a for a, _ in ranked if a.kind == kind)
                 for kind in dict.fromkeys(a.kind for a, _ in ranked)]))
            totals = {a: [0., 0.] for a in candidates}
            for _ in range(self.worlds):
                world = self.sample_world(obs, cards, wonders)
                if world is None:
                    break
                seed = self.rng.getrandbits(48)
                for action in candidates:
                    win, margin = self.finish(world, obs['seat'], action, seed)
                    totals[action][0] += win
                    totals[action][1] += margin
            chosen = max(candidates, key=totals.get)
            self.last_decision['chosen'] = next(detail for a, detail in ranked if a == chosen)
        self.memory[-1].update(chosen=chosen.card_id, kind=chosen.kind)
        return chosen

    def sample_world(self, obs, cards, wonders):
        seat = obs['seat']
        visible = {c for p in obs['players'] for c in p['buildings']}
        sold = {r['chosen'] for r in self.memory if r.get('kind') == 'sell'} - visible
        buried = {r['chosen'] for r in self.memory if r.get('kind') == 'wonder'}
        unavailable = visible | sold | buried | set(obs['hand'])
        hands = {seat: list(obs['hand'])}
        size = len(obs['hand'])
        for steps in (1, 2):
            record = next((r for r in reversed(self.memory) if r['age'] == 3
                           and r['turn'] == obs['turn'] - steps), None)
            if not record:
                return None
            possible = sorted(set(record['hand']) - unavailable - {record['chosen']})
            if len(possible) < size:
                return None
            hand = self.rng.sample(possible, size)
            hands[(seat + steps) % 3] = hand
            unavailable.update(hand)
        seen = visible | {c for r in self.memory for c in r['hand']}
        guilds = {c for c in cards if cards[c]['color'] == 'purple'}
        missing = self.rng.sample(sorted(guilds - seen), 5 - len(guilds & seen))
        deck = (set(cards) - guilds) | (guilds & seen) | set(missing)
        pool = sorted(deck - unavailable)
        # Distinguish known own removals. Other unseen burials and discards
        # are exchangeable here, an approximation for discard recovery.
        discard = sorted(sold) + self.rng.sample(pool, obs['discard_count'] - len(sold))
        g = Game.__new__(Game)
        g.cards, g.wonders = cards, wonders
        g.age, g.turn, g.phase = 3, obs['turn'], 'normal'
        g.discard, g.pending_recovery, g._last_cards = discard, [], {}
        g._after_recovery = None
        g.players = [Player(p['seat'], p['wonder_id'], p['side'], p['coins'],
                            hands[p['seat']], list(p['buildings']), [None]*p['stages_built'],
                            list(p['military_tokens']), set(p['free_uses']))
                     for p in obs['players']]
        return g

    def finish(self, world, seat, action, seed):
        g = copy.copy(world)
        g.players = copy.deepcopy(world.players)
        g.discard, g.pending_recovery, g._last_cards = list(world.discard), [], {}
        bots = [CalibratedBot(seed+i, self.weights, use_memory=False) for i in range(3)]
        first = True
        while g.phase != 'finished':
            if g.pending_recovery:
                i = g.pending_recovery[0]
                bots[i].wonders = g.wonders
                g.resolve_recovery(bots[i].recovery(g.recovery_options(), g.observe(i), g.cards))
                continue
            active = range(3) if g.phase == 'normal' else g._last_cards
            moves = {i: action if first and i == seat else bots[i].choose(
                g.observe(i), g.legal_actions(i), g.cards, g.wonders) for i in active}
            first = False
            g.submit_turn(moves)
        result = g.results()
        winners = result['winners']
        scores = [s['total'] for s in result['scores']]
        return (int(seat in winners)/len(winners),
                scores[seat] - max(s for i, s in enumerate(scores) if i != seat))
