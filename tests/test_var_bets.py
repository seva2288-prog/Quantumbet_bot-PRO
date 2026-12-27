# -*- coding: utf-8 -*-
"""Бумажные ставки ТБ/ТМ после отмены гола в 1-м тайме. Без сети."""
from datetime import datetime, timedelta

import pytest

from botcore import var_bets as vb


@pytest.fixture(autouse=True)
def pushes(tmp_path, monkeypatch):
    from botcore import app_tools
    sent = []
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda text: sent.append(text) or True)
    vb.set_path(str(tmp_path / 'var.json'))
    yield sent
    vb.set_path(None)


def fx(fid, el, h, a, events=None, short='1H'):
    d = {'fixture': {'id': fid, 'status': {'short': short, 'elapsed': el}},
         'league': {'id': 179, 'name': 'Premiership', 'country': 'Scotland'},
         'teams': {'home': {'id': 1, 'name': 'Dundee Utd'}, 'away': {'id': 2, 'name': 'Kilmarnock'}},
         'goals': {'home': h, 'away': a}}
    if events is not None:
        d['events'] = events
    return d


def var_ev(el, detail='Goal cancelled'):
    return {'time': {'elapsed': el, 'extra': None}, 'team': {'id': 1, 'name': 'Dundee Utd'},
            'player': {'name': 'Jesse Randall'}, 'type': 'Var', 'detail': detail}


ODDS = {'ou': {'0.5': {'over': 1.12, 'under': 6.5}},
        'ou1h': {'0.5': {'over': 1.9, 'under': 1.85}, '1.5': {'over': 2.6, 'under': 1.45}}}


class Api:
    def __init__(self):
        self.live, self.events, self.final, self.calls = [], [], [], []
        self.odds = ODDS

    def __call__(self, endpoint, params=None):
        self.calls.append(endpoint)
        if endpoint == '/fixtures':
            if params and params.get('ids'):
                return {'response': self.final}
            return {'response': self.live}
        if endpoint == '/fixtures/events':
            return {'response': self.events}
        if endpoint == '/odds/live':
            return {'odds': self.odds}
        return {'response': []}


T0 = datetime(2026, 12, 20, 15, 0, 0)


def run(api, now=T0):
    return vb.var_bets_job(request=api, parse_live=lambda r: (r['odds'], []), now=now)


def test_is_goal_cancel():
    assert vb.is_goal_cancel(var_ev(1))
    assert vb.is_goal_cancel(var_ev(1, 'Goal Disallowed - offside'))
    assert not vb.is_goal_cancel(var_ev(1, 'Goal confirmed'))
    assert not vb.is_goal_cancel(var_ev(1, 'Penalty cancelled'))


def test_cancel_in_first_half_places_four_bets_once():
    api = Api()
    api.live = [fx(1, 14, 0, 0, events=[])]
    assert run(api) == 0
    api.live = [fx(1, 16, 0, 0, events=[var_ev(16)])]
    assert run(api) == 1
    assert run(api) == 0          # повторно ту же отмену не пишет
    b = vb._load()['bets']
    assert len(b) == 1 and b[0]['line'] == '0.5'
    assert b[0]['odds'] == {'h1_over': 1.9, 'h1_under': 1.85}


def test_score_drop_then_event_is_one_bet():
    api = Api()
    api.live = [fx(1, 15, 1, 0, events=[])]
    run(api)
    api.live = [fx(1, 16, 0, 0, events=[])]
    api.events = []
    assert run(api) == 0          # откат счёта без события VAR — не ставим
    api.live = [fx(1, 17, 0, 0, events=[var_ev(16)])]
    assert run(api) == 1          # событие пришло позже — ставим, счёт до отмены из отката
    assert run(api) == 0
    b = vb._load()['bets']
    assert len(b) == 1 and b[0]['prev'] == [1, 0]


def test_score_flicker_without_var_no_bets():
    api = Api()
    api.events = []
    for i, sc in enumerate([(0, 1), (0, 0), (0, 1), (0, 0), (0, 1), (0, 0)]):
        api.live = [fx(1, 20 + i, *sc, events=[])]
        assert run(api, T0 + timedelta(seconds=30 * i)) == 0
    assert vb._load()['bets'] == []


def test_one_bet_per_match():
    api = Api()
    api.live = [fx(1, 10, 0, 0, events=[])]
    run(api)
    api.live = [fx(1, 12, 0, 0, events=[var_ev(12)])]
    assert run(api) == 1
    api.live = [fx(1, 30, 0, 0, events=[var_ev(12), var_ev(30, 'Goal Disallowed - offside')])]
    assert run(api) == 0
    assert len(vb._load()['bets']) == 1


def test_old_drop_records_and_duplicates_cleaned():
    bets = [{'id': '5:drop:25', 'fixture_id': '5'}, {'id': '5:drop:26', 'fixture_id': '5'},
            {'id': '7:var:3:None:1:goal cancelled', 'fixture_id': '7'},
            {'id': '7:var:20:None:1:goal cancelled', 'fixture_id': '7'}]
    vb._save({'live': {}, 'bets': bets})
    assert [b['id'] for b in vb._load()['bets']] == ['7:var:3:None:1:goal cancelled']


def test_second_half_cancel_ignored():
    api = Api()
    api.live = [fx(1, 60, 0, 0, events=[], short='2H')]
    run(api)
    api.live = [fx(1, 61, 0, 0, events=[var_ev(61)], short='2H')]
    assert run(api) == 0
    assert vb._load()['bets'] == []


def test_old_cancel_on_first_sight_skipped():
    api = Api()
    api.live = [fx(1, 30, 0, 0, events=[var_ev(10)])]
    assert run(api) == 0


def test_line_follows_score_and_retry_odds():
    api = Api()
    api.odds = {}
    api.live = [fx(1, 20, 1, 0, events=[])]
    run(api)
    api.live = [fx(1, 21, 1, 0, events=[var_ev(21)])]   # отменили второй гол, счёт 1:0
    assert run(api) == 1
    b = vb._load()['bets'][0]
    assert b['line'] == '1.5' and b['odds'] is None
    api.odds = ODDS
    run(api, T0 + timedelta(seconds=30))
    b = vb._load()['bets'][0]
    assert b['odds'] == {'h1_over': 2.6, 'h1_under': 1.45}


def test_settle_and_report():
    api = Api()
    api.live = [fx(1, 14, 0, 0, events=[])]
    run(api)
    api.live = [fx(1, 16, 0, 0, events=[var_ev(16)])]
    run(api)
    api.live = []
    api.final = [{'fixture': {'id': 1, 'status': {'short': 'FT'}}, 'goals': {'home': 2, 'away': 0},
                  'score': {'halftime': {'home': 0, 'away': 0}}}]
    run(api, T0 + timedelta(minutes=120))
    b = vb._load()['bets'][0]
    assert b['status'] == 'settled'
    assert vb.bet_results(b) == {'h1_over': 'lost', 'h1_under': 'won'}
    rep = vb.build_report(60, now=T0 + timedelta(hours=3))
    m = rep['markets']
    assert m['h1_over']['roi'] == -100.0 and m['h1_under']['roi'] == 85.0
    assert rep['n'] == 1 and rep['pending'] == 0
    assert 'ТБ 1-й тайм' in vb.format_report(rep)


def test_no_live_response():
    assert vb.var_bets_job(request=lambda e, p=None: None, parse_live=lambda r: ({}, [])) == 0


def test_settle_at_half_time_from_live():
    api = Api()
    api.live = [fx(1, 14, 0, 0, events=[])]
    run(api)
    api.live = [fx(1, 16, 0, 0, events=[var_ev(16)])]
    run(api)
    h = fx(1, 45, 1, 0, events=[var_ev(16)], short='HT')
    h['score'] = {'halftime': {'home': 1, 'away': 0}}
    api.live = [h]
    run(api, T0 + timedelta(minutes=1))
    b = vb._load()['bets'][0]
    assert b['status'] == 'settled' and vb.bet_results(b) == {'h1_over': 'won', 'h1_under': 'lost'}


def test_push_once_for_any_half(pushes):
    api = Api()
    api.live = [fx(1, 60, 1, 0, events=[], short='2H')]
    run(api)
    api.events = [var_ev(61, 'Goal Disallowed - offside')]
    api.live = [fx(1, 62, 0, 0, events=[], short='2H')]
    run(api)
    api.live = [fx(1, 63, 0, 0, events=[var_ev(62)], short='2H')]      # API поправил минуту и причину
    run(api)
    assert len(pushes) == 1
    assert 'офсайд' in pushes[0] and 'Dundee Utd – Kilmarnock' in pushes[0]
    assert "Счёт 0:0 (было 1:0), сейчас 62'" in pushes[0]
    api.live = [fx(1, 80, 0, 0, events=[var_ev(62), var_ev(80)], short='2H')]
    run(api)
    assert len(pushes) == 2                                            # новая отмена в том же матче
    assert vb._load()['bets'] == []


def test_no_push_for_confirmed_goal_flicker_or_old_cancel(pushes):
    api = Api()
    api.live = [fx(1, 20, 1, 0, events=[var_ev(20, 'Goal confirmed')]), fx(2, 50, 0, 0, events=[var_ev(10)], short='2H')]
    run(api)
    api.live = [fx(1, 21, 0, 0, events=[])]
    run(api)
    assert pushes == []


def test_push_retried_when_telegram_fails(monkeypatch):
    from botcore import app_tools
    calls = []
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda text: calls.append(text) or len(calls) == 2)
    api = Api()
    api.live = [fx(1, 16, 0, 0, events=[var_ev(16)])]
    for _ in range(4):
        run(api)
    assert len(calls) == 2


def test_push_can_be_disabled(pushes, monkeypatch):
    from app.config import Config
    monkeypatch.setattr(Config, 'VAR_PUSH_ENABLED', False)
    api = Api()
    api.live = [fx(1, 16, 0, 0, events=[var_ev(16)])]
    assert run(api) == 1 and pushes == []


def red_ev(el, pid=7, detail='Red Card', extra=None):
    return {'time': {'elapsed': el, 'extra': extra}, 'team': {'id': 2, 'name': 'Kilmarnock'},
            'player': {'id': pid, 'name': 'J. Smith' if pid else None}, 'type': 'Card', 'detail': detail}


def test_red_card_first_half_push_once(pushes):
    api = Api()
    api.live = [fx(1, 20, 0, 1, events=[dict(red_ev(20), detail='Yellow Card')])]
    run(api)
    assert pushes == []
    api.live = [fx(1, 22, 0, 1, events=[red_ev(21, pid=None)])]
    run(api)
    api.live = [fx(1, 23, 0, 1, events=[red_ev(22)])]                       # API дописал игрока и поправил минуту
    run(api)
    assert len(pushes) == 1
    assert pushes[0].startswith('🟥 Красная карточка в 1-м тайме\nDundee Utd – Kilmarnock\nСчёт 0:1, сейчас 22\'')
    api.live = [fx(1, 23, 0, 1, events=[red_ev(22), red_ev(23, pid=8)])]    # второй игрок той же команды
    run(api)
    assert len(pushes) == 2
    assert vb._load()['bets'] == []


def test_red_card_in_stoppage_time_seen_at_half_time(pushes):
    api = Api()
    api.live = [fx(1, 45, 0, 0, events=[])]
    run(api)
    api.live = [fx(1, 45, 0, 0, events=[red_ev(45, detail='Second Yellow card', extra=3)], short='HT')]
    run(api)
    assert len(pushes) == 1
    assert "вторая жёлтая" in pushes[0] and "Удалён: Kilmarnock, J. Smith, 45+3'" in pushes[0] and 'перерыв' in pushes[0]


def test_red_card_second_half_or_old_not_pushed(pushes):
    api = Api()
    api.live = [fx(1, 40, 0, 0, events=[red_ev(10)]), fx(2, 60, 0, 0, events=[red_ev(59)], short='2H')]
    run(api)
    run(api)
    assert pushes == []


def test_red_push_can_be_disabled(pushes, monkeypatch):
    from app.config import Config
    monkeypatch.setattr(Config, 'RED_PUSH_ENABLED', False)
    api = Api()
    api.live = [fx(1, 21, 0, 0, events=[red_ev(21)])]
    run(api)
    assert pushes == []


def test_push_log_both_halves_and_stoppage(pushes):
    api = Api()
    api.live = [fx(1, 20, 0, 0, events=[]), fx(2, 88, 1, 1, events=[], short='2H')]
    run(api)
    late = {'time': {'elapsed': 90, 'extra': 4}, 'team': {'id': 2, 'name': 'Kilmarnock'},
            'player': {'name': 'X'}, 'type': 'Var', 'detail': 'Goal Disallowed - handball'}
    api.live = [fx(1, 21, 0, 0, events=[var_ev(21)]), fx(2, 90, 1, 1, events=[late], short='2H')]
    run(api, now=T0 + timedelta(minutes=1))
    assert len(pushes) == 2
    log = vb._load()['log']
    assert {(e['fixture_id'], e['half'], e['minute'], e['sent']) for e in log} == {
        ('1', '1', "21'", True), ('2', '2', "90+4'", True)}
    rep = vb.push_log(days=3650)
    assert rep['summary'] == {'var_1': {'found': 1, 'sent': 1}, 'var_2': {'found': 1, 'sent': 1}}
    run(api, now=T0 + timedelta(minutes=2))
    assert len(vb._load()['log']) == 2          # повторно не пишет


def test_push_log_marks_failed_send(monkeypatch):
    from botcore import app_tools
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda text: False)
    api = Api()
    api.live = [fx(1, 60, 0, 0, events=[var_ev(60)], short='2H')]
    for _ in range(4):
        run(api)
    e = vb._load()['log'][0]
    assert e['sent'] is False and e['tries'] == vb.PUSH_TRIES and e['half'] == '2'


def test_half_of():
    assert vb.half_of('2H', 45) == '1'      # 45+2 первого тайма, увиденная уже во 2-м
    assert vb.half_of('2H', 90) == '2' and vb.half_of('ET', 105) == 'ET' and vb.half_of('1H', 30) == '1'
