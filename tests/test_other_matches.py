# -*- coding: utf-8 -*-
"""«Другие лиги сегодня»: отбор матчей вне лиг бота, кэш, ошибки API. Без сети."""
import pytest

from botcore import other_matches as om
from botcore.common import app
from botcore.lm_helpers import _app_league_ids


@pytest.fixture(autouse=True)
def clean():
    om._cache.clear()
    yield
    om._cache.clear()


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
