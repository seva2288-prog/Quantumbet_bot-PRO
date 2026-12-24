# -*- coding: utf-8 -*-
"""«Другие лиги сегодня»: отбор матчей вне лиг бота, кэш, ошибки API. Без сети."""
import pytest

from botcore import live_extras
from botcore import other_matches as om
from botcore.common import app
from botcore.lm_helpers import _app_league_ids


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    om.set_path(str(tmp_path / 'var_leagues.json'))
    monkeypatch.setattr(om, 'Thread', lambda **k: type('T', (), {'start': lambda self: None})())
    om._cache.clear()
    om._var.clear()
    live_extras._details_cache.clear()
    yield
    om._cache.clear()
    om._var.clear()
    om.set_path(None)


def fx(fid, lid, ts=1000, short='NS', elapsed=None, goals=(None, None), flag='https://media.api-sports.io/flags/tr.svg'):
    return {'fixture': {'id': fid, 'timestamp': ts, 'status': {'short': short, 'elapsed': elapsed}},
            'league': {'id': lid, 'name': 'Cup', 'country': 'Turkey', 'flag': flag},
            'goals': {'home': goals[0], 'away': goals[1]},
            'teams': {'home': {'name': f'H{fid}'}, 'away': {'name': f'A{fid}'}}}


def test_only_other_leagues_sorted_with_state():
    own = next(iter(_app_league_ids()))
    data = {'response': [fx(3, 206, 3000), fx(1, own), fx(2, 206, 2000, '2H', 60, (1, 0)),
                         fx(4, 667, 4000, 'FT', 90, (0, 0), flag=None), fx(5, 667, 5000, 'PST')]}
    rows = om.today(lambda *a: data)['matches']
    assert [(r['fixture_id'], r['state']) for r in rows] == [(2, 'live'), (3, 'soon'), (4, 'final'), (5, 'off')]
    assert rows[0]['minute'] == 60 and rows[0]['home_goals'] == 1 and rows[0]['country_code'] == 'tr'
    assert rows[2]['country_code'] == ''


def test_cache_and_api_failure():
    calls = []

    def req(endpoint, params):
        calls.append(params)
        return {'response': [fx(1, 206)]} if len(calls) == 1 else None
    assert len(om.today(req, now_ts=100)['matches']) == 1
    om.today(req, now_ts=100 + om.CACHE_SECONDS - 1)
    assert len(calls) == 1
    assert len(om.today(req, now_ts=100 + om.CACHE_SECONDS)['matches']) == 1     # API упал: отдаём прошлый список
    assert len(calls) == 2
    om._cache.clear()
    assert om.today(lambda *a: None) is None


def test_route(monkeypatch):
    monkeypatch.setattr(om, 'today', lambda: None)
    with app.test_request_context('/api/other_matches'):
        from botcore import routes_app
        assert routes_app.api_other_matches()[1] == 502
        monkeypatch.setattr(om, 'today', lambda: {'date': 'd', 'matches': []})
        assert routes_app.api_other_matches().get_json() == {'status': 'ok', 'date': 'd', 'matches': []}


def var_ev(detail, minute=23, team=1):
    return {'type': 'Var', 'detail': detail, 'time': {'elapsed': minute}, 'team': {'id': team}, 'player': {'name': 'P'}}


def test_var_marks_stay_after_final_and_league_flag():
    live = {**fx(2, 206, 2000, '2H', 60, (1, 0)), 'events': [var_ev('Goal cancelled'), var_ev('Penalty confirmed', 50)]}
    state = {'short': '2H'}

    def req(endpoint, params):
        if params.get('live'):
            return {'response': [live]}
        return {'response': [fx(2, 206, 2000, state['short'], 60, (1, 0)), fx(3, 667)]}
    r = om.today(req, now_ts=100)
    assert r['var_checking'] and r['matches'][1]['league_var'] is None
    assert [(v['minute'], v['text'], v['cancel']) for v in r['matches'][1]['var']] == [
        (23, 'гол отменён', True), (50, 'пенальти назначен', False)]
    state['short'] = 'FT'                                       # матч ушёл из лайва, отметка осталась
    assert len(om.today(req, now_ts=200)['matches'][1]['var']) == 2


def test_scan_leagues_once_and_retry_after_failure():
    calls = []

    def req(endpoint, params):
        calls.append(params)
        if params.get('league') == 2:
            return None
        if params.get('league'):
            return {'response': [fx(i, 1) for i in range(25)]}
        return {'response': [{'events': [var_ev('Card upgrade')]}, {'events': None}]}
    assert om.scan_leagues([1, 2], req, now_ts=1000) == 1
    assert om._load_leagues() == {'1': {'var': 2, 'n': 25, 'at': 1000}}
    n = len(calls)
    assert om.scan_leagues([1], req, now_ts=2000) == 0 and len(calls) == n
    assert om.scan_leagues([1], req, now_ts=1000 + 15 * 86400) == 1


def test_match_card_like_live(monkeypatch):
    monkeypatch.setattr(live_extras, 'my_bets_by_fixture', lambda f: {2: [{'selection': 'П1', 'odds': 2, 'stake': 1}]})
    monkeypatch.setattr(live_extras, 'late85_flags', lambda f: {})
    item = fx(2, 206, 2000, '2H', 60, (1, 0))
    item['teams']['home']['id'] = 1
    item['events'] = [var_ev('Goal Disallowed - offside'), var_ev('Goal confirmed', 40, 9)]

    def req(endpoint, params):
        return {'response': [item]}
    om.today(req)
    m = om.match_card(2, req)
    assert [(e['kind'], e['side'], e['detail']) for e in m['events']] == [('var', 'home', 'офсайд'),
                                                                        ('var_other', 'away', 'гол засчитан')]
    assert m['is_live'] and m['score'] == '1:0' and m['my_bets'][0]['status']['state'] == 'passing'
    assert om.match_card(999, req) is None
