# -*- coding: utf-8 -*-
"""«Вероятные исходы»: вероятности, фильтр цены, стратегия probable, расчёт новых ставок. Без сети."""
import botcore.strat_combined as sc
from botcore import probable, clv_tracker
from botcore.autobet import determine_bet_result
from botcore.football_api import FootballAPI


def books(soft_1x=1.19, soft_12=1.27):
    return {'all_bookmakers': {
        'Pinnacle': {'home': 1.60, 'draw': 4.0, 'away': 5.8, '1x': 1.15, 'x2': 2.3, '12': 1.25,
                     'over25': 1.85, 'under25': 2.02, 'btts_yes': 1.9, 'btts_no': 1.9,
                     'over15': 1.28, 'under15': 3.7},
        'Bet365': {'home': 1.62, 'draw': 3.9, 'away': 5.5, '1x': soft_1x, '12': soft_12,
                   'over25': 1.83, 'under25': 2.0, 'over15': 1.27, 'under15': 3.4},
        'Marathon': {'home': 1.61, 'draw': 3.8, 'away': 5.6, '1x': 1.17, 'over15': 1.26, 'under15': 3.5},
    }}


def test_sorted_by_probability_and_no_bet_without_price():
    res = probable.probable_outcomes(books())
    probs = [r['prob'] for r in res['outcomes']]
    assert probs == sorted(probs, reverse=True) and len(res['outcomes']) == 5
    assert res['outcomes'][0]['label'] == '1X'          # самый вероятный исход
    assert res['best'] is None                          # кэфы не выше честного -> ставки нет
    assert all(r['verdict'] != 'bet' for r in res['outcomes'])


def test_bet_when_probable_and_price_above_fair():
    res = probable.probable_outcomes(books(soft_1x=1.23))   # честный 1X ≈ 1.19 -> перевес ~3.5%
    assert res['best']['label'] == '1X' and res['best']['verdict'] == 'bet'
    assert res['best']['bookmaker'] == 'Bet365' and 2 <= res['best']['edge'] <= 15


def test_low_probability_is_not_a_bet():
    data = books()
    data['all_bookmakers']['Bet365']['away'] = 6.6          # П2 с перевесом, но p ≈ 16%
    data['all_bookmakers']['Marathon']['away'] = 6.0
    res = probable.probable_outcomes(data, top_n=20)
    p2 = next(r for r in res['outcomes'] if r['label'] == 'П2')
    assert p2['verdict'] == 'low_prob' and res['best'] is None


def test_derived_lines_are_info_only():
    data = books()
    for bm in data['all_bookmakers'].values():
        bm.pop('over15', None), bm.pop('under15', None)
    data['all_bookmakers']['Bet365']['over35'] = 9.0
    res = probable.probable_outcomes(data, top_n=20)
    tb15 = next(r for r in res['outcomes'] if r['label'] == 'ТБ 1.5')
    assert tb15['derived'] and tb15['prob_source'] == 'расчёт' and tb15['verdict'] == 'no_price'
    tb35 = next(r for r in res['outcomes'] if r['label'] == 'ТБ 3.5')
    assert tb35['derived'] and tb35['verdict'] in ('info', 'suspicious')


def test_derived_probabilities_match_market():
    d = probable.derived_probabilities(0.60, 0.17, 0.53)
    assert 0.74 < d['over15'] < 0.80 and 0.27 < d['over35'] < 0.34
    assert d['lambda_home'] > d['lambda_away']
    even = probable.derived_probabilities(0.36, 0.36, 0.5)
    assert abs(even['lambda_home'] - even['lambda_away']) < 0.01


def fixture(fid, league=39, status='NS'):
    return {'fixture': {'id': fid, 'date': '2030-12-20T15:00:00+00:00', 'status': {'short': status}},
            'teams': {'home': {'name': f'H{fid}'}, 'away': {'name': f'A{fid}'}},
            'league': {'id': league, 'name': 'L'}}


def test_find_probable_picks(monkeypatch):
    monkeypatch.setattr(sc.Config, 'PROBABLE_BETS_ENABLED', True, raising=False)
    monkeypatch.setattr(sc.Config, 'MARKET_LEAGUE_IDS', [39], raising=False)
    monkeypatch.setattr(sc.storage, 'load_bank', lambda: 1000.0)
    odds = {1: books(soft_1x=1.23), 2: books(), 3: books(soft_1x=1.23), 4: books(soft_1x=1.23),
            5: books(soft_1x=1.23)}
    matches = [fixture(1), fixture(2), fixture(3, league=140), fixture(4, status='1H'), fixture(5)]
    picks = sc.find_probable_picks(matches, exclude=[{'fixture_id': 5}], get_odds=odds.get)
    assert [p['fixture_id'] for p in picks] == [1]
    p = picks[0]
    assert p['source'] == 'probable' and p['best_bet']['label'] == '1X'
    assert p['best_bet']['market_anchored'] and p['best_bet']['odds'] == 1.23
    assert p['probable'][0]['label'] == '1X' and p['match_time'] != '?'
    monkeypatch.setattr(sc.Config, 'PROBABLE_BETS_ENABLED', False, raising=False)
    assert sc.find_probable_picks(matches, get_odds=odds.get) == []


def test_new_selections_settle():
    assert determine_bet_result('ТБ 1.5', 1, 1) == 'win'
    assert determine_bet_result('ТМ 3.5', 2, 2) == 'loss'
    assert determine_bet_result('ТБ 2.5', 2, 1) == 'win'
    assert determine_bet_result('ТМ 2.5 📉', 1, 1) == 'win'
    assert determine_bet_result('12', 0, 0) == 'loss' and determine_bet_result('12', 1, 0) == 'win'
    assert determine_bet_result('1X', 0, 1) == 'loss'
    assert clv_tracker.normalize_selection('over15', 'ТБ 1.5') == 'ТБ 1.5'
    assert clv_tracker.normalize_selection('12', '12') == '12'
    assert clv_tracker.outcome('ТМ 3.5', 2, 1) == 'win'
    p, src, _ = clv_tracker.closing_from_odds(books(), 'ТБ 1.5')
    assert src == 'Pinnacle' and 0.7 < p < 0.8


def test_extract_odds_extra_lines():
    api = FootballAPI.__new__(FootballAPI)

    def bet(bid, name, values):
        return {'id': bid, 'name': name, 'values': [{'value': v, 'odd': str(o)} for v, o in values]}
    odds = api._extract_best_odds([{'bookmaker': {'name': 'Pinnacle'}, 'bets': [
        bet(1, 'Match Winner', [('Home', 2.0), ('Draw', 3.6), ('Away', 3.9)]),
        bet(12, 'Double Chance', [('Home/Draw', 1.3), ('Home/Away', 1.33), ('Draw/Away', 1.85)]),
        bet(5, 'Goals Over/Under', [('Over 1.5', 1.30), ('Under 1.5', 3.40), ('Over 2.5', 1.9),
                                    ('Under 2.5', 1.98), ('Over 3.5', 3.1), ('Under 3.5', 1.36),
                                    ('Over 11.5', 50.0)]),
    ]}])
    b = odds['all_bookmakers']['Pinnacle']
    assert (b['12'], b['over15'], b['under15'], b['over35'], b['under35']) == (1.33, 1.30, 3.40, 3.1, 1.36)
    assert (odds['over_odds'], odds['under_odds']) == (1.9, 1.98)
