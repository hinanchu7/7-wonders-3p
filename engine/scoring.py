"""Final scoring, including optimal allocation of flexible science symbols."""
from itertools import product

def score_player(game, seat):
    player = game.players[seat]
    result = {'wonder': 0, 'treasury': player.coins // 3, 'military': sum(player.military_tokens),
              'blue': 0, 'yellow': 0, 'science': 0, 'purple': 0}
    sciences = {'compass': 0, 'gear': 0, 'tablet': 0}
    wild = 0
    for source, effect in game.effects_with_sources(seat):
        typ = effect['type']
        bucket = 'wonder' if source == 'wonder' else source
        if typ == 'victory_points': result[bucket] += effect['amount']
        elif typ == 'science': sciences[effect['symbol']] += effect['amount']
        elif typ == 'science_choice': wild += effect['amount']
        elif typ == 'points_per_card':
            seats = game.scope_seats(seat, effect['scope'])
            count = sum(game.cards[c]['color'] in effect['colors'] for i in seats for c in game.players[i].buildings)
            result[bucket] += count * effect['amount_per_card']
        elif typ == 'points_per_wonder_stage':
            result[bucket] += sum(game.players[i].stages_built for i in game.scope_seats(seat, effect['scope'])) * effect['amount_per_stage']
        elif typ == 'points_if_wonder_complete' and game.next_stage(seat) is None:
            result[bucket] += effect['amount']
    def science_value(counts):
        return sum(n*n for n in counts) + 7 * min(counts)
    values = []
    for assignments in product(range(3), repeat=wild):
        counts = list(sciences.values())
        for index in assignments: counts[index] += 1
        values.append(science_value(counts))
    result['science'] = max(values)
    result['total'] = sum(result.values())
    return result

def final_results(game):
    scores = [score_player(game, i) for i in range(3)]
    best = max((scores[i]['total'], game.players[i].coins) for i in range(3))
    winners = [i for i in range(3) if (scores[i]['total'], game.players[i].coins) == best]
    return {'scores': scores, 'winners': winners}
