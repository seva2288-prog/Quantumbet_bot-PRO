# -*- coding: utf-8 -*-
"""Уведомления по «Моим ставкам»: гол, красная, результат. Без сети."""
from datetime import datetime, timedelta, timezone

import pytest

from botcore import my_bets, my_bets_push as mp, var_bets

T0 = datetime(2027, 1, 2, 15, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def sent(tmp_path, monkeypatch):
    from botcore import app_tools
    out = []
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda text: out.append(text) or True)
    my_bets.set_db_path(str(tmp_path / 'my.db'))
    mp.set_path(str(tmp_path / 'push.json'))
    var_bets.set_path(str(tmp_path / 'var.json'))
    yield out
    mp.set_path(None)
    var_bets.set_path(None)


def bet(sel='ТБ 2.5', fid=7, **kw):
    return my_bets.add_bet({'fixture_id': fid, 'home': 'A', 'away': 'B', 'kickoff_ts': int(T0.timestamp()),
                            'selection': sel, 'odds': 1.9, 'stake': 100, **kw}, now=T0 - timedelta(hours=1))


def fx(h, a, short='1H', el=20, events=(), ft=None, fid=7):
    return {'fixture': {'id': fid, 'timestamp': int(T0.timestamp()), 'status': {'short': short, 'elapsed': el}},
            'teams': {'home': {'id': 1, 'name': 'Arsenal'}, 'away': {'id': 2, 'name': 'Chelsea'}},
            'goals': {'home': h, 'away': a}, 'events': list(events),
            'score': {'fulltime': {'home': ft[0], 'away': ft[1]} if ft else {'home': None, 'away': None}}}


def ev(typ, detail, el, name='Saka', team=1):
    return {'type': typ, 'detail': detail, 'time': {'elapsed': el, 'extra': None},
            'team': {'id': team, 'name': 'Arsenal'}, 'player': {'id': len(name), 'name': name}}


GOAL = ev('Goal', 'Normal Goal', 23)


class Run:
    def __init__(self):
        self.calls, self.now = [], T0

    def __call__(self, f, step=30):
        self.now += timedelta(seconds=step)

        def request(ep, params=None):
            self.calls.append((ep, params))
            return {'response': [f] if f else []}
        return mp.my_bets_push_job(request=request, now=self.now)


def test_no_requests_without_bets_or_before_kickoff(sent):
    r = Run()
    r(None)
    bet()
    r.now = T0 - timedelta(minutes=5)
    r(None)
    assert r.calls == [] and sent == []


def test_goal_with_scorer_once_then_result(sent):
    b = bet()
    r = Run()
    r(fx(0, 0))
    r(fx(1, 0, events=[GOAL]))
    r(fx(1, 0, events=[GOAL]))
    assert sent == ["⚽ Гол\nArsenal – Chelsea 1:0\n23' Saka\nСтавка: ТБ 2.5 @ 1.90, сумма 100\nНужно ещё 2 гола"]
    r(fx(3, 0, 'FT', 90, ft=(3, 0)))
    assert sent[1] == "🏁 Матч окончен\nArsenal – Chelsea 3:0\nСтавка: ТБ 2.5 @ 1.90, сумма 100\n✅ Выигрыш +90"
    assert my_bets.get_bet(b['id'])['result'] == 'win'
    n = len(r.calls)
    r(fx(3, 0, 'FT', 90, ft=(3, 0)))
    assert len(sent) == 2 and len(r.calls) == n      # закончен — больше не спрашиваем


def test_score_flicker_is_silent(sent):
    bet()
    r = Run()
    r(fx(0, 0))
    r(fx(0, 1))          # счёт без события: ждём
    r(fx(0, 0))
    assert sent == []
    r(fx(0, 1))
    r(fx(0, 1))          # подтвердился, автора нет
    assert len(sent) == 1 and "Сейчас 20'" in sent[0]
    r(fx(0, 0))
    r(fx(0, 1))          # мигнул обратно
    assert len(sent) == 1


def test_score_rollback(sent, monkeypatch):
    from app.config import Config
    bet()
    r = Run()
    r(fx(0, 0))
    r(fx(1, 0, events=[GOAL]))
    var = ev('Var', 'Goal cancelled', 24)
    r(fx(0, 0, events=[var]))
    assert len(sent) == 1                            # об отмене пишет var_bets
    r(fx(1, 0, events=[var, ev('Goal', 'Penalty', 30)]))
    assert "30' Saka (пенальти)" in sent[1]
    for _ in range(5):
        r(fx(0, 0, events=[var]))                    # события VAR нет — исправляем сами через 2 минуты
    assert len(sent) == 3 and sent[2].startswith('Счёт исправлен\nArsenal – Chelsea 0:0 (было 1:0)')


def test_red_both_halves_and_no_duplicate_from_var_bets(sent, monkeypatch):
    bet('П1')
    r = Run()
    r(fx(0, 0))
    red = ev('Card', 'Red Card', 21)
    r(fx(0, 0, events=[red]))
    r(fx(0, 0, '2H', 60, events=[red, ev('Card', 'Second Yellow card', 60, name='Rice')]))
    assert len(sent) == 2 and sent[0].startswith("🟥 Красная карточка\nArsenal – Chelsea 0:0\n21' Arsenal, Saka")
    assert '(вторая жёлтая)' in sent[1]
    # общий пуш о красной в 1-м тайме по этому матчу молчит, по чужому — приходит
    monkeypatch.setattr(mp, 'watched_fids', lambda: {'7'})
    live = [fx(0, 0, events=[red]), fx(0, 0, events=[red], fid=8)]
    var_bets.var_bets_job(request=lambda ep, p=None: {'response': live if (p or {}).get('live') else []},
                          parse_live=lambda d: ({}, []), now=datetime(2027, 1, 2, 15, 22))
    assert len(sent) == 3 and 'в 1-м тайме' in sent[2]


def test_bet_added_mid_match_does_not_retell(sent):
    bet()
    r = Run()
    r(fx(1, 0, events=[GOAL, ev('Card', 'Red Card', 10)]))
    r(fx(1, 0, events=[GOAL, ev('Card', 'Red Card', 10)]))
    assert sent == []
    assert mp.active_bets(r.now).keys() == {'7'}


def test_extra_time_uses_90_minutes(sent):
    a, b = bet('X'), bet('Ф1 -1.5')
    r = Run()
    r(fx(1, 1, '2H', 80))
    r(fx(2, 1, 'ET', 95, ft=(1, 1)))
    assert sent == ["🏁 Основное время окончено\nArsenal – Chelsea 1:1\nСтавка: X @ 1.90, сумма 100\n✅ Выигрыш +90\n"
                    "Ставка: Ф1 -1.5 @ 1.90, сумма 100\n"
                    "Отметьте результат в «Моих ставках»: этот исход бот не рассчитывает"]
    assert my_bets.get_bet(a['id'])['result'] == 'win' and my_bets.get_bet(b['id'])['result'] == 'pending'


def test_settle_fallback_uses_90_minutes():
    b = bet('П1')
    res = {'status': 'AET', 'is_final': True, 'goals': {'home': 2, 'away': 1}, 'fulltime': {'home': 1, 'away': 1}}
    my_bets.settle(now=T0 + timedelta(hours=3), get_result=lambda fid: res)
    assert my_bets.get_bet(b['id'])['result'] == 'loss'


def test_postponed_is_told_after_void(sent):
    b = bet('П1')
    r = Run()
    r(fx(None, None, 'PST', None))
    assert sent == []
    my_bets.set_result(b['id'], 'void')
    r(fx(None, None, 'PST', None))
    assert sent == ['🏁 Матч не сыгран\nArsenal – Chelsea\nСтавка: П1 @ 1.90, сумма 100\n↩️ Возврат']


def test_missing_kickoff_is_filled_and_failed_push_retried(monkeypatch):
    from botcore import app_tools
    tries = []
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda t: tries.append(t) or len(tries) > 1)
    b = bet('П1', kickoff_ts=None)
    r = Run()
    r(fx(0, 0))
    assert my_bets.get_bet(b['id'])['kickoff_utc'] == '2027-01-02 15:00:00'
    r(fx(0, 1, 'FT', 90, ft=(0, 1)))
    r(None)
    r(None)
    assert len(tries) == 2 and tries[0] == tries[1] and '❌ Проигрыш −100' in tries[0]
