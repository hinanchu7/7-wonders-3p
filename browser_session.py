"""Static browser session using the same game rules and trained bots."""
import copy
import json
import random
from dataclasses import asdict
from pathlib import Path
from engine.game import Game
from bots.strategic import StrategicBot
from bots.strategic_v1 import StrategicBot as StrategicBotV1
ROOT = Path(__file__).resolve().parent
WEIGHTS_PATH = ROOT / 'experiments' / 'run_102k_strategy' / 'trained_weights.json'

class Session:
    def __init__(self, seed=None, bot_version='v1'):
        if bot_version not in ('v1', 'v2'): raise ValueError('Unknown bot version')
        self.bot_version = bot_version
        self.game = Game(seed=seed)
        weights_path = WEIGHTS_PATH if bot_version == 'v1' else ROOT / 'experiments' / 'run_v2_formal' / 'trained_weights.json'
        if not weights_path.is_file():
            raise FileNotFoundError(f'Trained Bot weights not found: {weights_path}')
        self.weights = json.loads(weights_path.read_text(encoding='utf-8'))
        ai_rng = random.Random(seed)
        bot_class = StrategicBotV1 if bot_version == 'v1' else StrategicBot
        self.bots = {seat: bot_class(ai_rng.getrandbits(64), self.weights, use_memory=True)
                     for seat in (1, 2)}
        for bot in self.bots.values(): bot.record_decisions = True
        self.catalogues = {seat: (copy.deepcopy(self.game.cards), copy.deepcopy(self.game.wonders))
                           for seat in self.bots}
        self.events = []
        self.decisions = []
        self.player_actions = []
        self.revision = 0
        self._settle()

    def _log(self, message):
        self.events.append(message)

    def _card(self, cid):
        c = self.game.cards[cid]
        return {'id':cid, 'name':c['name'], 'age':c['age'], 'color':c['color'],
                'cost':c['cost'], 'effects':c['effects'],
                'chains':[self.game.cards[target]['name'] for target in c['chains_to']]}

    def _ai_choose(self, seat):
        g = self.game
        bot = self.bots[seat]
        action = bot.choose(g.observe(seat), g.legal_actions(seat), *self.catalogues[seat])
        self.decisions.append({'seat': seat, 'observation': g.observe(seat), 'decision': copy.deepcopy(bot.last_decision)})
        return action

    def _settle(self):
        g = self.game
        while True:
            if g.pending_recovery:
                seat = g.pending_recovery[0]
                options = g.recovery_options()
                if not options:
                    self._log({'type':'recovery_empty','seat':seat})
                    old_age = g.age
                    g.resolve_recovery(None)
                    self._age_event(old_age)
                elif seat != 0:
                    cid = self.bots[seat].recovery(list(options), g.observe(seat), self.catalogues[seat][0])
                    self._log({'type':'recovery','seat':seat,'card':g.cards[cid]['name']})
                    old_age = g.age
                    g.resolve_recovery(cid)
                    self._age_event(old_age)
                else:
                    return
            elif g.phase == 'extra' and 0 not in g._last_cards:
                self._submit({i:self._ai_choose(i) for i in g._last_cards})
            else:
                return

    def _age_event(self, age):
        g=self.game
        if g.age != age or g.phase == 'finished':
            self._log({'type':'military','age':age,'tokens':[list(p.military_tokens) for p in g.players]})

    def _submit(self, actions):
        g=self.game; age=g.age; turn=g.turn; phase=g.phase
        entries=[]
        for seat,a in sorted(actions.items()):
            entry={'seat':seat,'kind':a.kind,'payment':asdict(a.payment)}
            if seat == 0 or a.kind == 'build': entry['card']=g.cards[a.card_id]['name']
            entries.append(entry)
        g.submit_turn(actions)
        self._log({'type':'turn','age':age,'turn':turn,'phase':phase,'actions':entries})
        self._age_event(age)

    def act(self, index, revision):
        g=self.game
        if revision != self.revision: raise ValueError('页面状态已过期，请刷新页面。')
        if g.pending_recovery or g.phase == 'finished': raise ValueError('当前不能出牌。')
        options=g.legal_actions(0)
        if type(index) is not int or not 0 <= index < len(options): raise ValueError('请选择有效行动。')
        self.player_actions.append({'observation': g.observe(0), 'action': asdict(options[index])})
        actions={i:self._ai_choose(i) for i in (range(3) if g.phase=='normal' else g._last_cards) if i != 0}
        actions[0]=options[index]
        self._submit(actions)
        self._settle()
        self.revision += 1

    def recover(self, cid, revision):
        g=self.game
        if revision != self.revision: raise ValueError('页面状态已过期，请刷新页面。')
        if not g.pending_recovery or g.pending_recovery[0] != 0 or cid not in g.recovery_options():
            raise ValueError('请选择有效的弃牌。')
        old_age=g.age
        g.resolve_recovery(cid)
        self.player_actions.append({'age': old_age, 'phase': 'recovery', 'card': cid})
        self._log({'type':'recovery','seat':0,'card':g.cards[cid]['name']})
        self._age_event(old_age)
        self._settle()
        self.revision += 1

    def snapshot(self):
        g=self.game; players=[]
        for p in g.players:
            w=g.wonders[p.wonder_id]
            stages=[{'stage':x['stage'],'cost':x['cost'],'effects':x['effects'],'built':x['stage']<=p.stages_built} for x in w['sides'][p.side]['stages']]
            science={'compass':0,'gear':0,'tablet':0,'wild':0}
            for effect in g.player_effects(p.seat):
                if effect['type']=='science': science[effect['symbol']]+=effect['amount']
                elif effect['type']=='science_choice': science['wild']+=effect['amount']
            players.append({'seat':p.seat,'wonder':w['name'],'side':p.side,'coins':p.coins,
                'shields':sum(e['amount'] for e in g.player_effects(p.seat) if e['type']=='shields'),
                'military_tokens':list(p.military_tokens),'starting_resource':w['starting_resource'],
                'production':g.production(p.seat),'science':science,'stages':stages,
                'buildings':[self._card(c) for c in p.buildings]})
        legal=[]
        if not g.pending_recovery and g.phase!='finished':
            for i,a in enumerate(g.legal_actions(0)):
                legal.append({'index':i,'card_id':a.card_id,'kind':a.kind,'payment':asdict(a.payment)})
        recovery=[self._card(c) for c in g.recovery_options()] if g.pending_recovery and g.pending_recovery[0]==0 else []
        return {'revision':self.revision,'age':g.age,'turn':g.turn,'phase':g.phase,
                'players':players,'hand':[self._card(c) for c in g.players[0].hand],
                'legal':legal,'recovery':recovery,'discard_count':len(g.discard),
                'events':self.events[-35:], 'results':g.results() if g.phase=='finished' else None}

_session = None
def dispatch_json(payload):
    global _session
    request = json.loads(payload)
    method = request.get('method')
    if method == 'new':
        _session = Session(bot_version=request.get('bot_version', 'v1'))
    elif _session is None:
        raise RuntimeError('The game is not initialized')
    elif method == 'act':
        _session.act(request.get('index'), request.get('revision'))
    elif method == 'recover':
        _session.recover(request.get('card_id'), request.get('revision'))
    elif method == 'export':
        if _session.game.phase != 'finished': raise ValueError('The game must be finished before exporting.')
        return json.dumps({'format_version': 1, 'bot': _session.bot_version, 'weights': _session.weights,
                           'players': [{'seat': p.seat, 'wonder': p.wonder_id, 'side': p.side} for p in _session.game.players],
                           'player_actions': _session.player_actions, 'ai_decisions': _session.decisions,
                           'events': _session.events, 'results': _session.game.results()}, ensure_ascii=False)
    else:
        raise ValueError('Unknown request')
    return json.dumps(_session.snapshot(), ensure_ascii=False)
