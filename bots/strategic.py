"""Situation-aware heuristic with optional, imperfect hand memory.

This is a testable policy, not a calibrated opponent model. It has no access
to engine internals or hidden hands. Coefficients are deliberately modest.
"""
from collections import Counter
from itertools import product

from bots.policies import MemoryBot

SYMBOLS = ('compass', 'gear', 'tablet')


def player_effects(player, cards, wonders):
    for cid in player['buildings']:
        yield from cards[cid]['effects']
    board = wonders[player['wonder_id']]['sides'][player['side']]['stages']
    for stage in board[:player['stages_built']]:
        yield from stage['effects']


def production(player, cards, wonders, tradable_only=False):
    board = wonders[player['wonder_id']]
    sources = [[board['starting_resource']]]
    for effect in player_effects(player, cards, wonders):
        if tradable_only and not effect.get('tradable', False):
            continue
        if effect['type'] == 'production':
            for resource, amount in effect['resources'].items():
                sources.extend([[resource] for _ in range(amount)])
        elif effect['type'] == 'choice_production':
            sources.extend([list(effect['choices']) for _ in range(effect['amount'])])
    return sources


def science_score(counts, wild=0):
    best = 0
    for assignment in product(SYMBOLS, repeat=wild):
        current = counts.copy()
        current.update(assignment)
        best = max(best, sum(current[s] ** 2 for s in SYMBOLS) + 7 * min(current[s] for s in SYMBOLS))
    return best


def science_state(player, cards, wonders):
    counts = Counter()
    wild = 0
    for effect in player_effects(player, cards, wonders):
        if effect['type'] == 'science':
            counts[effect['symbol']] += effect['amount']
        elif effect['type'] == 'science_choice':
            wild += effect['amount']
    return counts, wild


def shields(player, cards, wonders):
    return sum(e['amount'] for e in player_effects(player, cards, wonders) if e['type'] == 'shields')


def effects_resources(effects):
    sources = []
    for e in effects:
        if e['type'] == 'production':
            for r, n in e['resources'].items(): sources.extend([[r] for _ in range(n)])
        elif e['type'] == 'choice_production': sources.extend([e['choices']] * e['amount'])
    return sources


class StrategicBot(MemoryBot):
    def __init__(self, seed=0, weights=None, use_memory=True):
        super().__init__(seed, weights)
        self.use_memory = use_memory

    def choose(self, obs, actions, cards, wonders):
        self.remember(obs)
        inferred = self.infer_passed_hands(obs) if self.use_memory else []
        context = self.context(obs, cards, wonders)
        values = []
        details = []
        for a in actions:
            base = self.value(obs, a, cards, wonders)
            strategy = self.strategy_value(obs, a, cards, wonders, context)
            memory = self.memory_value(obs, a, cards, inferred) if self.use_memory else 0
            values.append(base + strategy + memory)
            details.append({'card': a.card_id, 'kind': a.kind,
                            'payment': {'bank': a.payment.bank, 'left': a.payment.left, 'right': a.payment.right, 'method': a.payment.method},
                            'base': base, 'strategy': strategy, 'memory': memory,
                            'total': values[-1]})
        best = max(values)
        action = self.rng.choice([a for a, v in zip(actions, values) if abs(v-best)<1e-9])
        self.last_decision = {'age': obs['age'], 'turn': obs['turn'], 'phase': obs['phase'],
                              'hand': list(obs['hand']), 'options': details,
                              'chosen': {'card': action.card_id, 'kind': action.kind,
                                         'payment': {'bank': action.payment.bank, 'left': action.payment.left, 'right': action.payment.right, 'method': action.payment.method}}}
        self.memory[-1]['chosen'] = action.card_id
        return action

    def context(self, obs, cards, wonders):
        seat=obs['seat']; player=obs['players'][seat]
        own=production(player,cards,wonders)
        neighbors=[p for p in obs['players'] if p['seat'] != seat]
        nearby=[source for p in neighbors for source in production(p,cards,wonders,True)]
        stages=wonders[player['wonder_id']]['sides'][player['side']]['stages']
        demands=Counter()
        if player['stages_built'] < len(stages):
            demands.update(stages[player['stages_built']]['cost']['resources'])
        for cid in obs['hand']:
            demands.update(cards[cid]['cost']['resources'])
        counts,wild=science_state(player,cards,wonders)
        return {'own':own,'nearby':nearby,'demand':demands,'science':counts,'wild':wild,
                'my_shields':shields(player,cards,wonders),
                'opponent_shields':[shields(p,cards,wonders) for p in neighbors]}

    def strategy_value(self, obs, action, cards, wonders, ctx):
        player=obs['players'][obs['seat']]; card=cards[action.card_id]
        if action.kind == 'sell':
            return 0.6 if player['coins'] < 3 and obs['age'] < 3 else 0.0
        if action.kind == 'wonder':
            stage=wonders[player['wonder_id']]['sides'][player['side']]['stages'][player['stages_built']]
            effects=stage['effects']
        else:
            effects=card['effects']
        value=0.0
        for e in effects:
            typ=e['type']
            if typ in ('production','choice_production'):
                options=effects_resources([e])
                # Replace the original uniform production estimate with a
                # scarcity/demand estimate; choices remain one unit each.
                old=len(options)*self.weights['resources']*(4-obs['age'])/3
                estimates=[]
                for options_for_one in options:
                    best=0.0
                    for r in options_for_one:
                        own=sum(r in x for x in ctx['own'])
                        available=sum(r in x for x in ctx['nearby'])
                        base=1.0 if own == 0 else 0.55 if own == 1 else 0.2
                        scarcity=0.35 if available == 0 else 0.12 if available == 1 else 0.0
                        need=min(ctx['demand'][r],4)*0.08
                        best=max(best,base+scarcity+need)
                    estimates.append(best)
                value += self.weights['resources']*(4-obs['age'])/3*sum(estimates)-old
                # Flexibility can satisfy different future costs, even though
                # the source still produces only one resource per turn.
                if typ == 'choice_production' and obs['age'] < 3:
                    missing = sum(not any(r in source for source in ctx['own']) for r in e['choices'])
                    value += self.weights['resources'] * 0.12 * max(0, missing-1) * (3-obs['age'])/2
            elif typ == 'science':
                counts=ctx['science']; wild=ctx['wild']
                after=counts.copy(); after[e['symbol']]+=e['amount']
                actual=science_score(after,wild)-science_score(counts,wild)
                simple=counts.copy(); simple[e['symbol']]+=e['amount']
                old=(sum(simple[s]**2 for s in SYMBOLS)+7*min(simple[s] for s in SYMBOLS)
                     -sum(counts[s]**2 for s in SYMBOLS)-7*min(counts[s] for s in SYMBOLS))
                value+=(actual-old)*self.weights['science']
                # Existing science and future chain options increase the value
                # of developing a route, discounted as the game progresses.
                future = (3-obs['age']) * (0.3 + 0.18*sum(counts.values()))
                if action.kind == 'build':
                    future += 0.2 * sum(cards[c]['color']=='green' for c in card['chains_to'])
                value += min(1.5, future) * self.weights['science']
            elif typ == 'shields':
                current=ctx['my_shields']; n=e['amount']; points=(1,3,5)[obs['age']-1]
                def result(ours,theirs):
                    return points if ours>theirs else -1 if ours<theirs else 0
                swing=sum(result(current+n,x)-result(current,x) for x in ctx['opponent_shields'])
                value += 0.22*swing*self.weights['military']
            elif typ == 'trade_discount':
                # A discount matters only where a neighbor has eligible sources.
                targets=[]
                if e['neighbor'] in ('left','both'): targets.append((obs['seat']+1)%3)
                if e['neighbor'] in ('right','both'): targets.append((obs['seat']-1)%3)
                group={'wood','stone','ore','clay'} if e['resource_group']=='common' else {'glass','papyrus','cloth'}
                count=sum(any(r in group for r in source) for i in targets for source in production(obs['players'][i],cards,wonders,True))
                value += self.weights['trade']*(min(count,3)-1)*(4-obs['age'])/3
        # Buying resources also gives a rival money; early liquidity is useful.
        total=action.payment.bank+action.payment.left+action.payment.right
        if player['coins']-total < 2 and obs['age'] < 3:
            value -= 0.5*self.weights['coins']
        return value

    def memory_value(self, obs, action, cards, inferred):
        value=super().memory_value(obs,action,cards,inferred)
        if obs['phase'] != 'normal': return value
        card=cards[action.card_id]
        direction=1 if obs['age'] in (1,3) else -1
        incoming_seat=(obs['seat']-direction)%3
        # A seen hand two passes away will return next turn. A card can still
        # be removed before then, so this is a weak, uniform-removal estimate.
        if action.kind=='build' and obs['turn'] < 6:
            own_effects=card['effects']
            produced={r for source in effects_resources(own_effects) for r in source}
            own_symbols=[e['symbol'] for e in own_effects if e['type']=='science']
            for hand in inferred:
                if hand['seat']!=incoming_seat: continue
                possible=hand['possible_cards']
                if len(possible)<2: continue
                survival=hand['survival_estimate']*(len(possible)-1)/len(possible)
                gain=0.0
                for cid in possible:
                    future=cards[cid]
                    if produced & set(future['cost']['resources']): gain+=0.12
                    if own_symbols and future['color']=='green': gain+=0.18
                value+=min(0.8,gain*survival)
        # Estimate whether the selected card would otherwise return in three
        # turns under a uniform-removal model. This is not an observed fact.
        remaining=len(obs['hand'])-1
        if obs['turn'] <= 3 and remaining >= 2:
            survives=max(0,remaining-2)/remaining
            rarity=1-survives
            if action.kind=='build':
                useful=2.0 if card['color'] in ('green','red') else 1.0
                value += 0.3*rarity*useful
        # Taking, burying or selling the card prevents the next recipient from
        # selecting it. Use only that player's public buildings as a weak proxy.
        target=(obs['seat']+direction)%3
        opp=obs['players'][target]
        if card['color']=='green':
            symbols=[e['symbol'] for e in card['effects'] if e['type']=='science']
            existing=Counter(e['symbol'] for cid in opp['buildings'] for e in cards[cid]['effects'] if e['type']=='science')
            if symbols and sum(existing.values())>0:
                old=science_score(existing); new=existing.copy();new[symbols[0]]+=1
                value+=min(1.2,0.12*(science_score(new)-old))
            # Denial is useful only when the card is actually removed from
            # the hand; selling and burial deserve the same consideration.
            if symbols:
                counts=existing
                after=counts.copy(); after[symbols[0]]+=1
                threat=science_score(after)-science_score(counts)
                value+=min(1.0,0.08*threat)
        elif card['color']=='red' and action.kind != 'build':
            value+=0.25
        return value
