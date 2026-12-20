# -*- coding: utf-8 -*-
"""Пуш об отмене гола по VAR. Без сети."""
import pytest

from botcore import var_alerts as va


@pytest.fixture(autouse=True)
def tmp_file(tmp_path):
    va.set_path(str(tmp_path / 'var.json'))
    yield
    va.set_path(None)


def fx(fid, el, h, a, events=None):
    d = {'fixture': {'id': fid, 'status': {'short': '1H', 'elapsed': el}},
         'league': {'id': 179, 'name': 'Premiership', 'country': 'Scotland'},
         'teams': {'home': {'id': 1, 'name': 'Dundee Utd'}, 'away': {'id': 2, 'name': 'Kilmarnock'}},
         'goals': {'home': h, 'away': a}}
    if events is not None:
        d['events'] = events
    return d


def var_ev(el, detail='Goal cancelled'):
    return {'time': {'elapsed': el, 'extra': None}, 'team': {'id': 1, 'name': 'Dundee Utd'},
            'player': {'name': 'Jesse Randall'}, 'type': 'Var', 'detail': detail}


class Api:
    def __init__(self):
        self.live, self.events, self.calls = [], [], []

    def __call__(self, endpoint, params=None):
        self.calls.append(endpoint)
        if endpoint == '/fixtures':
            return {'response': self.live}
        if endpoint == '/fixtures/events':
            return {'response': self.events}
        return {'response': []}


def run(api, out):
    return va.var_alerts_job(request=api, notify=lambda t: out.append(t) or True)


def test_is_goal_cancel():
    assert va.is_goal_cancel(var_ev(1))
    assert va.is_goal_cancel(var_ev(1, 'Goal Disallowed - offside'))
    assert not va.is_goal_cancel(var_ev(1, 'Goal confirmed'))
    assert not va.is_goal_cancel(var_ev(1, 'Penalty cancelled'))
    assert not va.is_goal_cancel({'type': 'Goal', 'detail': 'Normal Goal'})


def test_var_event_in_live_once():
    api, out = Api(), []
    api.live = [fx(1, 14, 0, 0, events=[])]
    assert run(api, out) == 0
    api.live = [fx(1, 16, 0, 0, events=[var_ev(16)])]
    assert run(api, out) == 1
    assert 'Dundee Utd — Kilmarnock' in out[0] and "16' Dundee Utd, Jesse Randall" in out[0]
    assert run(api, out) == 0          # повторно не пишет


def test_score_drop_fetches_events():
    api, out = Api(), []
    api.live = [fx(1, 15, 1, 0)]       # лайв-ответ без событий
    run(api, out)
    api.live = [fx(1, 17, 0, 0)]
    api.events = [var_ev(16, 'Goal Disallowed - offside')]
    assert run(api, out) == 1
    assert '/fixtures/events' in api.calls
    assert 'офсайд' in out[0] and 'До отмены было: 1:0' in out[0]
    assert run(api, out) == 0


def test_drop_then_late_event_no_duplicate():
    api, out = Api(), []
    api.live = [fx(1, 15, 1, 0, events=[])]
    run(api, out)
    api.live = [fx(1, 16, 0, 0, events=[])]   # событие VAR ещё не пришло
    assert run(api, out) == 1
    api.live = [fx(1, 17, 0, 0, events=[var_ev(16)])]
    assert run(api, out) == 0


def test_old_cancel_on_first_sight_skipped():
    api, out = Api(), []
    api.live = [fx(1, 60, 0, 0, events=[var_ev(16)])]
    assert run(api, out) == 0
    api.live = [fx(2, 17, 0, 0, events=[var_ev(16)])]
    assert run(api, out) == 1         # свежая отмена у нового матча — пишет


def test_two_cancels_same_match():
    api, out = Api(), []
    api.live = [fx(1, 10, 0, 0, events=[])]
    run(api, out)
    api.live = [fx(1, 16, 0, 0, events=[var_ev(16)])]
    run(api, out)
    api.live = [fx(1, 70, 0, 0, events=[var_ev(16), var_ev(70)])]
    assert run(api, out) == 1
    assert len(out) == 2


def test_api_down():
    out = []
    assert va.var_alerts_job(request=lambda e, p=None: None, notify=out.append) == 0
