# -*- coding: utf-8 -*-
"""/api/live: идущий матч еврокубка виден, даже если поиск переписал кэш на другие матчи. Без сети."""
from datetime import datetime, timedelta

import pytest

pytest.importorskip('flask')


def _fixture(fid, league_id, start_utc, short='2H', elapsed=60):
    return {'fixture': {'id': fid, 'timestamp': int((start_utc - datetime(1970, 1, 1)).total_seconds()),
                        'status': {'short': short, 'elapsed': elapsed}},
            'league': {'id': league_id, 'name': 'UEFA Europa Conference League'},
            'teams': {'home': {'name': 'FC Midtjylland'}, 'away': {'name': 'Hajduk Split'}},
            'goals': {'home': 1, 'away': 0}}


def test_market_league_match_survives_new_search(monkeypatch):
    from botcore import common, live_extras, routes_live
    monkeypatch.setattr(common, 'ADMIN_TOKEN', 'tok')
    monkeypatch.setattr(routes_live.Config, 'MARKET_LEAGUE_IDS', [848, 2], raising=False)
    started = datetime.utcnow() - timedelta(minutes=60)
    batch = {101: _fixture(101, 848, started)}
    calls = []

    def fake_batch(day):
        calls.append(day)
        return batch
    monkeypatch.setattr(routes_live, '_fetch_live_batch', fake_batch)
    # кэш после нового поиска: только завтрашние матчи
    monkeypatch.setattr(routes_live.storage, 'load_cache', lambda: {'all_analyzed': [], 'top_matches': []})
    monkeypatch.setattr(live_extras, 'enrich_live', lambda items, request=None: items)
    r = routes_live.app.test_client().get('/api/live', headers={'X-Admin-Token': 'tok'})
    d = r.get_json()
    assert d['count'] >= 1, d
    assert any(m.get('fixture_id') == 101 for m in d['matches'])
