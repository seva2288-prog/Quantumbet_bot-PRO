# -*- coding: utf-8 -*-
"""/widget.json: данные виджета айфона. Без сети."""
import json
from datetime import datetime, timezone

from botcore import widget_feed as wf

NOW = datetime(2027, 1, 1, 16, 0, tzinfo=timezone.utc).timestamp()     # 19:00 МСК


def _bet(fid, when, result='pending', **kw):
    return {'fixture_id': fid, 'home': 'A', 'away': 'B', 'league': 'L', 'match_time': when, 'bet': 'П2 💎',
            'odds': 2.0, 'min_odds': 1.9, 'prob': 55.4, 'stake': 30.0, 'profit': 0, 'result': result, **kw}


def test_next_sorted_scores_and_no_money():
    hist = [_bet(1, '02.01.2027 18:00'), _bet(2, '01.01.2027 18:00'), _bet(3, '01.01.2027 10:00'), _bet(4, ''),
            _bet(5, '31.12.2026 18:00', 'win', profit=30.0, home_goals=0, away_goals=2),
            _bet(6, '30.12.2026 18:00', 'loss', profit=-30.0, home_goals=1, away_goals=0),
            _bet(7, '01.11.2026 18:00', 'loss', profit=-30.0)]
    asked = []

    def batch(day):
        asked.append(day)
        return {2: {'fixture': {'status': {'short': '2H', 'elapsed': 57}}, 'goals': {'home': 1, 'away': None}}}
    d = wf.build(hist, NOW, batch)
    assert [x['id'] for x in d['next']] == [2, 1]               # старый без итога и без времени не показаны
    assert d['next'][0]['s'] == [1, 0, 57, 'LIVE'] and d['next'][1]['s'] is None
    assert d['next'][0]['b'] == 'П2' and d['next'][0]['p'] == 55
    assert d['next'][0]['t'] == int(datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc).timestamp() * 1000)
    assert asked == ['2027-01-01']
    assert [x['id'] for x in d['done']] == [5, 6, 7]
    assert d['form'] == {'days': 30, 'w': 1, 'n': 2, 'roi': 0.0}
    assert not {'stake', 'profit', 'bank'} & set(json.dumps(d).replace('"', ' ').split())


def test_no_live_request_before_kickoff():
    def batch(day):
        raise AssertionError('лишний запрос к API')
    assert wf.build([_bet(1, '02.01.2027 18:00')], NOW, batch)['next'][0]['s'] is None


def test_open_without_token(monkeypatch):
    monkeypatch.setattr(wf, '_cache', {'ts': 0.0, 'data': None})
    monkeypatch.setattr(wf.storage, 'load_history', lambda: [])
    r = wf.app.test_client().get('/widget.json')
    assert r.status_code == 200 and r.get_json()['next'] == []
