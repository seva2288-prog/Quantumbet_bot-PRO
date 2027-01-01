# -*- coding: utf-8 -*-
"""Бумага «Фаворит и ТБ растут вместе»: условие, момент ставки, учёт по ROI. Без сети."""
from datetime import datetime, timezone

import pytest

from botcore import app_extra, clv_tracker, fav_over, line_watch, strategy_auto

FIRST = {'home': 1.90, 'draw': 3.70, 'away': 4.20, 'over25': 1.90, 'under25': 1.98}
LAST = {'home': 1.72, 'draw': 3.95, 'away': 5.00, 'over25': 1.72, 'under25': 2.20}
KICK = int(datetime(2030, 1, 5, 15, 0, tzinfo=timezone.utc).timestamp())      # 18:00 МСК
NOW = KICK - 2 * 3600                                                         # 16:00 МСК, обновлений больше не будет


@pytest.fixture(autouse=True)
def tmp(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    strategy_auto.set_path(str(tmp_path / 'state.json'))
    line_watch.set_path(str(tmp_path / 'line.json'))
    yield
    clv_tracker._db_path = None
    strategy_auto.set_path(None)
    line_watch.set_path(None)


def odds(pin=LAST, at=NOW - 600):
    return {'all_bookmakers': {'Pinnacle': dict(pin), 'Bet365': {**pin, 'over25': 1.70}, '1xBet': {**pin, 'over25': 1.78}},
            'updated_at': datetime.fromtimestamp(at, timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}


def rec(first_h=30, **kw):
    row = [KICK - first_h * 3600] + [FIRST[k] for _, k in line_watch.SELECTIONS]
    return {'fid': 5, 'home': 'H', 'away': 'A', 'league': 'L', 'league_id': 39, 'ts': KICK, 'points': [row], **kw}


def run(r=None, o=None, now=NOW, fetch=lambda *a: None):
    calls = []
    fav_over.check(r or rec(), o or odds(), now, fetch=fetch, record=lambda m, source, best_bet: calls.append((m, source, best_bet)) or True)
    return calls


def test_both_up_gives_over_at_best_price():
    (m, source, bb), = run()
    assert source == 'paper_fav_over' and (bb['label'], bb['odds'], bb['bookmaker']) == ('ТБ 2.5', 1.78, '1xBet')
    assert m['match_time'] == '05.01.2030 18:00'


def test_needs_both_moves():
    assert not run(o=odds({**FIRST, 'over25': 1.72, 'under25': 2.20}))         # вырос только ТБ
    assert not run(o=odds({**LAST, 'over25': 1.90, 'under25': 1.98}))          # вырос только фаворит
    dog = {**LAST, 'home': 2.30, 'draw': 3.50, 'away': 3.20}
    assert not run(o=odds(dog))                                               # вырос аутсайдер


def test_away_favourite():
    flip = lambda d: {**d, 'home': d['away'], 'away': d['home']}
    r = rec()
    r['points'][0][1:4] = [FIRST['away'], FIRST['draw'], FIRST['home']]
    assert len(run(r, odds(flip(LAST)))) == 1


def test_league_history_and_window():
    assert not run(rec(league_id=2))                 # еврокубков в бэктесте не было
    assert not run(rec(first_h=6))                   # первый замер слишком поздний
    assert not run(now=KICK - 5 * 3600)
    assert not run(now=KICK + 60)


def test_waits_for_last_update():
    # 05.01 20:00 МСК: в 16:00 ждём обновления к 19:40, в 19:45 уже нет; к 18:00 ждать нечего
    kick = KICK + 2 * 3600
    assert fav_over.update_expected(kick, NOW)
    assert not fav_over.update_expected(kick, kick - 15 * 60)
    assert not fav_over.update_expected(KICK, NOW)
    assert fav_over.update_expected(KICK + 15 * 3600, KICK + 11 * 3600)        # через полночь: 06:05


def test_stale_line_is_refetched():
    old = odds(at=NOW - 3 * 3600)
    assert not run(o=old)
    assert not run(o=old, fetch=lambda *a: old)
    assert len(run(o=old, fetch=lambda *a: odds())) == 1


def test_job_records_once_and_counts_by_roi():
    f = {'fixture_id': 5, 'ts': KICK, 'league_id': 39, 'home': 'H', 'away': 'A', 'league': 'L'}
    first = KICK - 30 * 3600
    job = lambda o, now: line_watch.line_watch_job([f], fetch_league=lambda *a: {5: o}, notify=lambda t: None, now=now)
    job(odds(FIRST, first), first)
    job(odds(), NOW)
    job(odds(), NOW + 1200)
    clv_tracker.settle_results(now=datetime(2030, 1, 6, tzinfo=timezone.utc),
                               get_result=lambda fid: {'status': 'FT', 'is_final': True, 'goals': {'home': 2, 'away': 1}})
    s = next(x for x in app_extra.paper_summary()['strategies'] if x['source'] == 'paper_fav_over')
    assert (s['n'], s['settled'], s['profit'], s['metric']) == (1, 1, 0.78, 'roi')
    assert s['verdict_text'] == 'Ждём: 1 из 300 матчей, ROI +78.0%'
