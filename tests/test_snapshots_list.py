# -*- coding: utf-8 -*-
"""/api/snapshots: старт — первый по времени снимок, число снимков — моменты замера. Без сети."""
import pytest

pytest.importorskip('flask')


def test_first_last_order_and_count(monkeypatch):
    from botcore import common, routes_data
    monkeypatch.setattr(common, 'ADMIN_TOKEN', 'tok')
    times = ['2026-12-16 21:00:00', '2026-12-17 09:00:00', '2026-12-17 17:00:00']
    p1 = [2.44, 2.50, 2.57]
    rows = []
    for t, o in zip(times, p1):
        for sel, odd in (('1', o), ('X', 3.7), ('2', 2.7), ('1X', 1.46), ('X2', 1.57)):
            rows.append({'fixture_id': 5, 'selection': sel, 'odds': odd, 'created_at': t,
                         'home': 'Antwerp', 'away': 'OH Leuven', 'league': 'Jupiler', 'match_time': '18.12.2026 22:45'})
    rows.reverse()                                            # как в базе: новые сверху
    monkeypatch.setattr(routes_data, '_lm_snapshots_since', lambda cutoff: rows)
    monkeypatch.setattr(routes_data.storage, 'load_cache', lambda: {})
    r = routes_data.app.test_client().get('/api/snapshots?days=7', headers={'X-Admin-Token': 'tok'})
    item = r.get_json()['snapshots'][0] if 'snapshots' in r.get_json() else r.get_json()['matches'][0]
    assert item['first']['1'] == 2.44 and item['last']['1'] == 2.57
    assert item['snapshot_count'] == 3
    a = {x['selection']: x for x in item['anomalies']}
    assert a['1']['first'] == 2.44 and a['1']['last'] == 2.57 and a['1']['trend'] == pytest.approx(5.3, abs=0.1)
