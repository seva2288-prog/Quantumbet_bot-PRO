# -*- coding: utf-8 -*-
"""«Лишний гол на табло»: отмена гола у А, потом гол Б. Без сети."""
from datetime import timedelta

import pytest

from botcore import phantom_score as ps
from botcore import var_bets as vb
from tests.test_var_bets import Api, T0, fx, var_ev, run  # noqa: F401


@pytest.fixture(autouse=True)
def paths(tmp_path, monkeypatch):
    from botcore import app_tools
    sent = []
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda text: sent.append(text) or True)
    vb.set_path(str(tmp_path / 'var.json'))
    ps.set_path(str(tmp_path / 'ph.json'))
    yield sent
    vb.set_path(None)
    ps.set_path(None)


LIVE_ODDS = {'ou': {'1.5': {'over': 2.1, 'under': 1.7}}, '1x2': {'1': 3.4, 'X': 3.1, '2': 2.2},
             'ou1h': {}}


def goal(el, team):
    return {'time': {'elapsed': el}, 'team': {'id': team}, 'type': 'Goal', 'detail': 'Normal Goal'}


def play_dundee(api, t=T0):
    api.odds = LIVE_ODDS
    api.live = [fx(10, 15, 1, 0, events=[], short='1H')]
    run(api, t)
    api.live = [fx(10, 17, 0, 0, events=[var_ev(16)], short='1H')]
    run(api, t + timedelta(minutes=2))
    api.live = [fx(10, 53, 0, 1, events=[var_ev(16)], short='2H')]
    run(api, t + timedelta(minutes=50))


def test_signal_after_other_team_scores(paths):
    api = Api()
    play_dundee(api)
    sig = ps._load()['signals']
    assert len(sig) == 1
    s = sig[0]
    assert s['score'] == [0, 1] and s['phantom'] == [1, 1] and s['side'] == 0
    assert s['line'] == '1.5' and s['odds']['over'] == 2.1
    text = [t for t in paths if 'Проверь табло' in t]
    assert len(text) == 1 and 'на табло 1:1' in text[0] and 'Настоящий счёт 0:1' in text[0]
    # повтор прохода не даёт второго сигнала
    api.live = [fx(10, 60, 0, 1, events=[var_ev(16)], short='2H')]
    run(api, T0 + timedelta(minutes=60))
    assert len(ps._load()['signals']) == 1


def test_no_signal_when_same_team_scores_first(paths):
    api = Api()
    api.live = [fx(11, 15, 1, 0, events=[], short='1H')]
    run(api)
    api.live = [fx(11, 17, 0, 0, events=[var_ev(16)], short='1H')]
    run(api, T0 + timedelta(minutes=2))
    api.live = [fx(11, 30, 1, 0, events=[var_ev(16)], short='1H')]
    run(api, T0 + timedelta(minutes=15))
    api.live = [fx(11, 40, 1, 1, events=[var_ev(16)], short='1H')]
    run(api, T0 + timedelta(minutes=25))
    assert ps._load()['signals'] == []


def test_score_dropped_after_event(paths):
    """Событие VAR пришло раньше, чем API убрал гол со счёта."""
    api = Api()
    api.live = [fx(12, 15, 1, 0, events=[], short='1H')]
    run(api)
    api.live = [fx(12, 16, 1, 0, events=[var_ev(16)], short='1H')]
    run(api, T0 + timedelta(minutes=1))
    api.live = [fx(12, 17, 0, 0, events=[var_ev(16)], short='1H')]
    run(api, T0 + timedelta(minutes=2))
    api.live = [fx(12, 30, 0, 1, events=[var_ev(16)], short='1H')]
    run(api, T0 + timedelta(minutes=15))
    s = ps._load()['signals']
    assert len(s) == 1 and s[0]['phantom'] == [1, 1]


def test_settle_reached_and_final(paths):
    api = Api()
    play_dundee(api)
    api.live = []
    final = fx(10, 90, 1, 1, short='FT')
    final['events'] = [goal(53, 2), goal(80, 1)]
    api.final = [final]
    run(api, T0 + timedelta(hours=2))
    s = ps._load()['signals'][0]
    assert s['status'] == 'settled' and s['ft'] == [1, 1]
    assert s['result'] == {'final_is_phantom': True, 'a_scored': True, 'over': True, 'reached': True}
    rep = ps.build_report(60, now=T0 + timedelta(hours=3))
    assert rep['n'] == 1 and rep['over_roi'] == 110.0
    assert 'Матч закончился этим счётом: 1/1' in ps.format_report(rep)


def test_outcome_next_goal_by_b():
    s = {'side': 0, 'score': [0, 1], 'phantom': [1, 1], 'line': '1.5'}
    r = ps.outcome(s, [1, 2], [1, 1, 0])
    assert r['reached'] is False and r['final_is_phantom'] is False and r['a_scored'] is True
