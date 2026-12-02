"""Policies receive observations, legal actions and public catalogues only."""
import random
from collections import Counter

DEFAULT = {'points':1.0,'resources':2.1,'science':1.25,'military':1.1,'coins':0.35,'chains':0.45,'wonder':1.0,'trade':0.6}

class Bot:
    def __init__(self, seed=0):
        self.rng=random.Random(seed)
        self.memory=[]
    def remember(self, obs):
        if not self.memory or (self.memory[-1]['age'],self.memory[-1]['turn'],self.memory[-1]['phase']) != (obs['age'],obs['turn'],obs['phase']):
            self.memory.append({'age':obs['age'],'turn':obs['turn'],'phase':obs['phase'],'hand':list(obs['hand'])})
    def recovery(self, options, obs, cards):
        return self.rng.choice(options) if options else None

class RandomBot(Bot):
    def choose(self, obs, actions, cards, wonders):
        self.remember(obs)
        return self.rng.choice(actions)

class SimpleBot(Bot):
    def choose(self, obs, actions, cards, wonders):
        self.remember(obs)
        build=[a for a in actions if a.kind=='build']
        wonder=[a for a in actions if a.kind=='wonder']
        choices=wonder if wonder and self.rng.random()<0.2 else build or [a for a in actions if a.kind=='sell']
        return self.rng.choice(choices)

class BalancedBot(Bot):
    def __init__(self, seed=0, weights=None):
        super().__init__(seed); self.weights={**DEFAULT,**(weights or {})}
    def choose(self, obs, actions, cards, wonders):
        self.remember(obs)
        scores=[self.value(obs,a,cards,wonders) for a in actions]
        best=max(scores)
        return self.rng.choice([a for a,v in zip(actions,scores) if abs(v-best)<1e-9])
    def value(self, obs, a, cards, wonders):
        w=self.weights; age=obs['age']; p=obs['players'][obs['seat']]; card=cards[a.card_id]
        if a.kind=='sell': return 3*w['coins'] + (0.8 if p['coins']<2 else 0)
        if a.kind=='wonder':
            stage=wonders[p['wonder_id']]['sides'][p['side']]['stages'][p['stages_built']]
            effects=stage['effects']; bonus=w['wonder']
        else: effects=card['effects']; bonus=len(card['chains_to'])*w['chains']*(4-age)/3
        val=bonus
        science=Counter()
        for c in p['buildings']:
            for e in cards[c]['effects']:
                if e['type']=='science': science[e['symbol']]+=e['amount']
        for e in effects:
            t=e['type']
            if t=='victory_points': val+=e['amount']*w['points']
            elif t in ('production','choice_production'):
                n=sum(e.get('resources',{}).values()) if t=='production' else e['amount']
                val+=n*w['resources']*(4-age)/3
            elif t=='science':
                counts=list(science.values()); old=sum(x*x for x in counts)+7*min(science[s] for s in ('compass','gear','tablet'))
                science[e['symbol']]+=e['amount']; new=sum(x*x for x in science.values())+7*min(science[s] for s in ('compass','gear','tablet'))
                val+=(new-old+1.2*(3-age))*w['science']
            elif t=='science_choice': val+=(3+2*len(science))*w['science']
            elif t=='shields':
                current=sum(x['amount'] for c in p['buildings'] for x in cards[c]['effects'] if x['type']=='shields')
                opponents=[sum(x['amount'] for c in q['buildings'] for x in cards[c]['effects'] if x['type']=='shields') for q in obs['players'] if q['seat']!=obs['seat']]
                swing=sum((1 if current+e['amount']>v else 0)-(1 if current>v else 0) for v in opponents)
                val+=(e['amount']*(4-age)/3+swing*age)*w['military']
            elif t=='coins': val+=e['amount']*w['coins']
            elif t=='trade_discount': val+=w['trade']*(4-age)
            elif t=='coins_per_card': val+=w['coins']*(2+age)
            elif t=='coins_per_wonder_stage': val+=w['coins']*e['amount_per_stage']*(p['stages_built']+1)
            elif t=='points_per_card':
                scopes=[p] if e['scope']=='self' else [q for q in obs['players'] if q['seat']!=obs['seat']]
                val+=e['amount_per_card']*sum(cards[c]['color'] in e['colors'] for q in scopes for c in q['buildings'])*w['points']
            elif t=='points_per_wonder_stage': val+=e['amount_per_stage']*(p['stages_built']+1)*w['points']
            elif t=='points_if_wonder_complete': val+=(4 if p['stages_built']>=2 else 1)*w['points']
            elif t in ('free_construction','play_last_card','construct_from_discard_free'): val+=3*w['wonder']*(4-age)/3
        val-=(a.payment.bank+a.payment.left+a.payment.right)*w['coins']
        val-=(a.payment.left+a.payment.right)*0.15
        return val

class MemoryBot(BalancedBot):
    """Use remembered passed hands to estimate an opponent's next choices.

    Unknown face-down removals are represented by a uniform survival estimate,
    not revealed identities or calibrated probabilities.
    """
    def choose(self, obs, actions, cards, wonders):
        self.remember(obs)
        inferred = self.infer_passed_hands(obs)
        scores = [self.value(obs, a, cards, wonders) + self.memory_value(obs, a, cards, inferred)
                  for a in actions]
        best = max(scores)
        action = self.rng.choice([a for a, value in zip(actions, scores) if abs(value-best)<1e-9])
        self.memory[-1]['chosen'] = action.card_id
        return action

    def remember(self, obs):
        super().remember(obs)
        record = self.memory[-1]
        if 'public_buildings' not in record:
            record['public_buildings'] = [c for p in obs['players'] for c in p['buildings']]

    def infer_passed_hands(self, obs):
        if obs['phase'] != 'normal': return []
        visible = {c for p in obs['players'] for c in p['buildings']}
        current = set(obs['hand'])
        direction = 1 if obs['age'] in (1, 3) else -1
        estimates = []
        for record in self.memory:
            steps = obs['turn'] - record['turn']
            if record['age'] != obs['age'] or record['phase'] != 'normal' or steps not in (1, 2): continue
            if 'chosen' not in record: continue
            originally_passed = set(record['hand']) - {record['chosen']}
            newly_public = visible - set(record['public_buildings'])
            revealed = originally_passed & newly_public
            remaining = originally_passed - visible - current
            unknown_removed = max(0, steps - 1 - len(revealed))
            probability = max(0.0, (len(remaining)-unknown_removed)/len(remaining)) if remaining else 0.0
            estimates.append({'seat': (obs['seat'] + direction*steps) % 3,
                              'possible_cards': sorted(remaining),
                              'survival_estimate': probability,
                              'unknown_removed': unknown_removed})
        return estimates

    def memory_value(self, obs, action, cards, inferred):
        if action.kind != 'build': return 0.0
        card = cards[action.card_id]
        if card['color'] != 'red': return 0.0
        shields = sum(e['amount'] for e in card['effects'] if e['type']=='shields')
        # Approximate pressure from red cards that could still be held by each
        # neighbor, with hidden removals discounted rather than treated as known.
        pressure = sum(sum(1 for cid in hand['possible_cards'] if cards[cid]['color']=='red')
                       * hand['survival_estimate'] for hand in inferred)
        return shields * min(pressure, 3.0) * 0.35 * self.weights['military']

class MilitaryBot(BalancedBot):
    def __init__(self,seed=0): super().__init__(seed,{'military':3.0})
class ScienceBot(BalancedBot):
    def __init__(self,seed=0): super().__init__(seed,{'science':3.0})

BOT_TYPES={'random':RandomBot,'simple':SimpleBot,'military':MilitaryBot,'science':ScienceBot,'balanced':BalancedBot,'memory':MemoryBot}
