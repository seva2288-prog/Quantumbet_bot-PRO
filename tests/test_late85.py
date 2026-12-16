# -*- coding: utf-8 -*-
"""Бумажный трекинг «гол после 85'»: снимок на 85', сигнал, итог, отчёт. Без сети."""
from datetime import datetime

import pytest

from botcore import late85 as l85


ALERTS = []


@pytest.fixture(autouse=True)
def tmp_file(tmp_path, monkeypatch):
    from botcore import app_tools
    ALERTS.clear()
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda text, post=None: ALERTS.append(text) or True)
    l85.set_path(str(tmp_path / 'late85.json'))
    yield
    l85.set_path(None)


def fx(fid, short, el, h, a):
    return {'fixture': {'id': fid, 'status': {'short': short, 'elapsed': el}},
            'league': {'id': 39}, 'teams': {'home': {'name': 'H%d' % fid}, 'away': {'name': 'A%d' % fid}},
            'goals': {'home': h, 'away': a}}


class Api:
    def __init__(self):
        self.live, self.ids, self.calls = [], [], []

    def __call__(self, endpoint, params=None):
        self.calls.append(endpoint)
        if endpoint == '/fixtures' and 'live' in params:
            return {'response': self.live}
        if endpoint == '/fixtures':
            return {'response': self.ids}
        return {'response': []}


def parse_live(_resp):
    return {'ou': {'1.5': {'over': 2.6, 'under': 1.45}, '2.5': {'over': 6.0}}, '1x2': {}}, []


PRE = {1: {'home': 0.70, 'draw': 0.18, 'away': 0.12, 'source': 'Pinnacle'},   # сильный фаворит дома
       2: {'home': 0.40, 'draw': 0.30, 'away': 0.30, 'source': 'Pinnacle'},   # без фаворита
       3: {'home': 0.10, 'draw': 0.15, 'away': 0.75, 'source': 'Pinnacle'}}   # фаворит в гостях ведёт


def run(api, t):
    return l85.late85_job(request=api, parse_live=parse_live,
                          pre_fetch=lambda fid: PRE[int(fid)], now=datetime(2026, 12, 20, t))


def test_fav_state():
    assert l85.fav_state(PRE[1], [1, 1]) == ('home', 'level')
    assert l85.fav_state(PRE[1], [0, 1]) == ('home', 'trails')
    assert l85.fav_state(PRE[3], [0, 1]) == ('away', 'leads')
    assert l85.fav_state(PRE[2], [0, 0]) == (None, None)
    assert l85.fav_state(None, [0, 0]) == (None, None)


def test_full_cycle_and_report():
    api = Api()
    api.live = [fx(1, '1H', 10, 0, 0), fx(2, '1H', 10, 0, 0), fx(3, '1H', 10, 0, 0)]
    assert run(api, 15) == 0
    api.live = [fx(1, '2H', 84, 1, 0) | {'goals': {'home': 0, 'away': 1}},   # фаворит проигрывает 0-1
                fx(2, '2H', 85, 1, 0), fx(3, '2H', 70, 0, 1)]
    assert run(api, 16) == 2
    assert run(api, 16) == 0                      # снимок делается один раз
    api.live = [fx(3, '2H', 86, 0, 1)]
    assert run(api, 16) == 1
    api.live = []
    api.ids = [fx(1, 'FT', 90, 1, 1), fx(2, 'FT', 90, 1, 0), fx(3, 'FT', 90, 0, 2)]
    run(api, 17)
    data = l85._load()
    assert data['1']['signal'] is True and data['1']['at85']['line'] == '1.5' and data['1']['at85']['over'] == 2.6
    assert data['2']['signal'] is False and data['3']['fav_state'] == 'leads'
    assert len(ALERTS) == 1 and 'СИГНАЛ' in ALERTS[0]          # одно уведомление, кэф 2.6 ≥ 2.4
    rep = l85.build_report(30, now=datetime(2026, 12, 21))
    assert rep['signal'] == {'n': 1, 'hits': 1, 'hit_rate': 1.0, 'priced': 1, 'avg_odds': 2.6, 'roi': 1.6}
    assert rep['no_fav']['hits'] == 0 and rep['fav_leads']['hits'] == 1 and rep['all']['n'] == 3
    assert rep['pending'] == 0
    txt = l85.format_report(rep)
    assert 'СИГНАЛ' in txt and 'Вывод рано' in txt


def test_old_records_without_snapshot_pruned():
    api = Api()
    api.live = [fx(5, '1H', 20, 0, 0)]
    l85.late85_job(request=api, parse_live=parse_live, pre_fetch=lambda fid: None, now=datetime(2026, 12, 1))
    assert '5' in l85._load()
    api.live = []
    l85.late85_job(request=api, parse_live=parse_live, pre_fetch=lambda fid: None, now=datetime(2026, 12, 5))
    assert l85._load() == {}
