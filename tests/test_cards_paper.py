# -*- coding: utf-8 -*-
"""Бумажная стратегия «Карточки»: формула, разбор линий, ставка + инверсия, CLV, расчёт. Без сети."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from botcore import cards_paper as cp

NOW = datetime(2030, 1, 5, 12, 0, tzinfo=timezone.utc)
KICK = NOW + timedelta(hours=6)


@pytest.fixture(autouse=True)
def tmp_state(tmp_path):
    cp.set_path(str(tmp_path / 'cards.json'))
    yield
    cp.set_path(None)


def odds_resp(pin_over, pin_under, line=4.5, other=None):
    books = [{'name': 'Pinnacle', 'bets': [{'id': 80, 'values': [
        {'value': f'Over {line}', 'odd': str(pin_over)}, {'value': f'Under {line}', 'odd': str(pin_under)},
        {'value': 'Over 4', 'odd': '1.5'}]}]}]
    if other:
        books.append({'name': 'Bet365', 'bets': [{'id': 80, 'values': [
            {'value': f'Over {line}', 'odd': str(other[0])}, {'value': f'Under {line}', 'odd': str(other[1])}]}]})
    return {'response': [{'bookmakers': books}]}


def stat(fid, hy, ay, hr=0, ar=0, status='FT'):
    return {'fixture': {'id': fid, 'status': {'short': status}},
            'statistics': [{'team': {'id': 1}, 'statistics': [{'type': 'Yellow Cards', 'value': hy},
                                                             {'type': 'Red Cards', 'value': hr}]},
                           {'team': {'id': 2}, 'statistics': [{'type': 'Yellow Cards', 'value': ay},
                                                             {'type': 'Red Cards', 'value': ar}]}]}


def odds_1x2(home, draw, away, book='Pinnacle'):
    return {'response': [{'bookmakers': [{'name': book, 'bets': [{'id': 1, 'values': [
        {'value': 'Home', 'odd': str(home)}, {'value': 'Draw', 'odd': str(draw)},
        {'value': 'Away', 'odd': str(away)}]}]}]}]}


def make_request(odds, yellow_per_match=3, final=None, x12=(2.6, 3.3, 2.8), red_per_match=0):
    def req(endpoint, params):
        if endpoint == '/fixtures' and 'date' in params:
            return {'response': [{'fixture': {'id': 77, 'date': KICK.isoformat(), 'referee': 'Strict Ref, England',
                                              'status': {'short': final and 'FT' or 'NS'}},
                                  'league': {'id': 39, 'name': 'Premier League'},
                                  'teams': {'home': {'id': 1, 'name': 'A'}, 'away': {'id': 2, 'name': 'B'}}}]}
        if endpoint == '/fixtures' and 'team' in params:
            return {'response': [{'fixture': {'id': 500 + i, 'status': {'short': 'FT'}}} for i in range(10)]}
        if endpoint == '/fixtures' and 'ids' in params:
            out = []
            for f in map(int, params['ids'].split('-')):
                if f == 77:
                    if final:
                        out.append(stat(77, *final))
                else:
                    out.append(stat(f, yellow_per_match, 0, red_per_match))
            return {'response': out}
        if endpoint == '/odds':
            if params.get('bet') == cp.BET_1X2:
                return odds_1x2(*x12) if x12 else {'response': []}
            return odds
        return {}
    return req


def test_p_over_matches_poisson_limit():
    # дисперсия ≈ среднее -> почти Пуассон: P(X>4.5 | μ=4.5) ≈ 0.468
    assert abs(cp.p_over(4.5, 4.5, vm=1.0001) - 0.4679) < 0.003
    assert cp.p_over(6, 4.5) > cp.p_over(4, 4.5)
    mu = cp.implied_mean(4.5, 0.45)
    assert abs(cp.p_over(mu, 4.5) - 0.45) < 1e-4


def test_parse_lines_and_main():
    lines = cp.parse_lines(odds_resp(1.95, 1.90, other=(2.05, 1.80)))
    assert set(lines) == {4.5}                       # целая линия 4 пропущена
    line, po = cp.pinnacle_main(lines)
    assert line == 4.5 and 0.48 < po < 0.50
    assert cp.best_side(lines, 4.5, 'over') == (2.05, 'Bet365')


def test_strict_referee_gives_over_and_inversion():
    st = cp._load()
    st['referees']['en'].append({'names': ['strict ref'], 'sum': 60.0, 'n': 30})        # +1.5 карточки за матч (со сжатием)
    cp._save(st)
    req = make_request(odds_resp(1.95, 1.90, other=(2.05, 1.80)), yellow_per_match=4)
    assert cp.find_job(req, NOW) == 1
    picks = cp._load()['picks']
    assert [(p['source'], p['side']) for p in picks] == [('paper_cards', 'over'), ('paper_cards_inv', 'under')]
    assert picks[0]['odds'] == 2.05 and picks[0]['edge'] >= 3
    assert cp.find_job(req, NOW) == 0                # матч уже разобран


def test_no_edge_no_pick_but_logged():
    # без данных о судье μ ≈ 4.5: при 2.05 / 1.80 перевеса от 3% нет
    assert cp.find_job(make_request(odds_resp(2.05, 1.80), yellow_per_match=4), NOW) == 0
    assert len(cp._load()['log']) == 1 and cp._load()['picks'] == []


def test_close_and_settle():
    st = cp._load()
    st['referees']['en'].append({'names': ['strict ref'], 'sum': 60.0, 'n': 30})
    cp._save(st)
    cp.find_job(make_request(odds_resp(1.95, 1.90, other=(2.05, 1.80)), yellow_per_match=4), NOW)
    # за 10 мин до старта Pinnacle сдвинулся на ТБ
    cp.close_job(make_request(odds_resp(1.70, 2.20)), KICK - timedelta(minutes=10))
    p = cp._load()['picks'][0]
    assert p['clv'] > 0 and p['close_line'] == 4.5
    # матч: 4 жёлтых + 1 красная = 5 > 4.5 -> ТБ выиграл, инверсия проиграла
    cp.settle_job(make_request(odds_resp(1.70, 2.20), final=(3, 1, 1, 0)), KICK + timedelta(hours=3))
    picks = cp._load()['picks']
    assert [p['result'] for p in picks] == ['win', 'loss']
    s = cp.summary()
    assert s['paper_cards']['n_settled'] == 1 and s['paper_cards']['roi'] > 0
    assert s['paper_cards_inv']['roi'] == -100.0
    assert any('карточки' in line for line in cp.report_lines())


def test_by_fixture_for_app():
    st = cp._load()
    st['referees']['en'].append({'names': ['strict ref'], 'sum': 60.0, 'n': 30})
    cp._save(st)
    cp.find_job(make_request(odds_resp(1.95, 1.90, other=(2.05, 1.80)), yellow_per_match=4), NOW)
    c = cp.by_fixture([77, 'x', None])[77]
    assert c['line'] == 4.5 and c['referee'] == 'Strict Ref' and c['p_model_over'] > 0.5
    assert c['pick']['side'] == 'over' and c['inv']['side'] == 'under'
    assert cp.by_fixture([78]) == {}


def test_red_cards_count_in_team_average():
    assert cp.team_avg(1, 2, make_request({}, yellow_per_match=3, red_per_match=1)) == 4


def test_strong_favourite_lowers_mean():
    odds = odds_resp(2.05, 1.80)
    cp.find_job(make_request(odds, yellow_per_match=4), NOW)
    even = cp._load()['log'][-1]
    st = cp._load()
    st['done'] = {}
    cp._save(st)
    cp.find_job(make_request(odds, yellow_per_match=4, x12=(1.20, 7.0, 15.0)), NOW)
    strong = cp._load()['log'][-1]
    assert strong['fav'] > 0.75 > even['fav'] and strong['mu'] < even['mu'] - 0.8


def test_no_1x2_odds_no_pick():
    assert cp.find_job(make_request(odds_resp(1.95, 1.90), yellow_per_match=6, x12=None), NOW) == 0
    assert cp._load()['log'] == []


def test_fav_prob_prefers_pinnacle():
    r = odds_1x2(2.0, 4.0, 4.0, 'Bet365')
    assert abs(cp.fav_prob(r) - 0.5) < 1e-9
    r['response'][0]['bookmakers'] += odds_1x2(4.0, 4.0, 2.0)['response'][0]['bookmakers']
    r['response'][0]['bookmakers'] += odds_1x2(1.1, 10, 20, 'X')['response'][0]['bookmakers']
    assert abs(cp.fav_prob(r) - 0.5) < 1e-9
    assert cp.fav_prob({'response': []}) is None


def test_referee_spellings_are_one_person():
    st = {'referees': {}}
    for n in ('A. Kitchen', 'Andrew Kitchen, England', 'A. Madley', 'Andy Madley', 'Andrew Madley', 'Robert Madley'):
        cp.add_ref_match(st, n, 39, 1.0)
    assert [r['n'] for r in st['referees']['en']] == [2, 3, 1]
    for n in ('José Munuera', 'Juan Martínez', 'Juan Martinez Munuera', 'Jose Luis Munuera Montero', 'J. Munuera',
              'J. Martinez', 'José Sánchez', 'Jose Maria Sanchez Martinez', 'Jose Antonio Sanchez Villalobos'):
        cp.add_ref_match(st, n, 140, 1.0)
    assert [r['n'] for r in st['referees']['es']] == [3, 3, 2, 1]
    assert cp.ref_effect(st, 'Andrew Kitchen', 40) == (2 / 12, 2)     # АПЛ и Чемпионшип — общие судьи
    assert cp.ref_effect(st, 'Andrew Kitchen', 78) == (0.0, 0)
    # одинаковая оценка у двух судей — не угадываем
    st = {'referees': {'en': [{'names': ['john smith'], 'sum': 9, 'n': 9}, {'names': ['jack smith'], 'sum': 1, 'n': 1}]}}
    assert cp.find_ref(st, 'J. Smith', 39) is None


def test_old_state_restarts_count_and_keeps_archive(tmp_path):
    old = {'referees': {'X': [1.0, 2]}, 'league_mean': {'39': 4.0}, 'updated_to': '2026-12-20', 'done': {},
           'picks': [{'fid': 1, 'source': 'paper_cards'}], 'log': [{'fid': 1}]}
    with open(cp._file(), 'w', encoding='utf-8') as f:
        json.dump(old, f)
    st = cp._load()
    assert st['picks'] == [] and st['log'] == [] and st['v1']['picks'] == old['picks']
    assert st['referees']['en'] and st['league_mean']['39'] > 4
    cp._save(st)
    assert cp._load()['v1']['picks'] == old['picks'] and cp.summary()['paper_cards']['n'] == 0
