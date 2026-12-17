# -*- coding: utf-8 -*-
"""Бумажная стратегия «Составы»: формула ротации, запись ставки и инверсии. Без сети."""
from datetime import datetime, timezone

from botcore import lineups, clv_tracker

NOW = datetime(2030, 1, 5, 17, 0, tzinfo=timezone.utc)
CORE_H = list(range(100, 111))     # основа хозяев
CORE_A = list(range(200, 211))


def xi(ids):
    return [{'player': {'id': i}} for i in ids]


def make_request(today_home, today_away):
    past = {f: {'response': [{'team': {'id': 1}, 'startXI': xi(CORE_H)},
                             {'team': {'id': 2}, 'startXI': xi(CORE_A)}]} for f in range(500, 506)}

    def req(endpoint, params):
        if endpoint == '/fixtures' and 'date' in params:
            return {'response': [{'fixture': {'id': 77, 'date': '2030-01-05T18:00:00+00:00', 'status': {'short': 'NS'}},
                                  'league': {'id': 848, 'name': 'UECL'},
                                  'teams': {'home': {'id': 1, 'name': 'Pafos'}, 'away': {'id': 2, 'name': 'Hearts'}}}]}
        if endpoint == '/fixtures' and 'team' in params:
            return {'response': [{'fixture': {'id': f, 'status': {'short': 'FT'}}} for f in range(500, 506)]}
        if endpoint == '/fixtures/lineups':
            if params['fixture'] == 77:
                return {'response': [{'team': {'id': 1}, 'startXI': xi(today_home)},
                                     {'team': {'id': 2}, 'startXI': xi(today_away)}]}
            return past[params['fixture']]
        return {}
    return req


ODDS = {'all_bookmakers': {'Pinnacle': {'home': 2.40, 'draw': 3.85, 'away': 2.70},
                           'Bet365': {'home': 2.45, 'draw': 3.7, 'away': 2.60}}}


def test_formula():
    past = [CORE_H] * 5
    assert lineups.rotation(CORE_H, past) == 0
    assert lineups.rotation(CORE_H[:7] + [1, 2, 3, 4], past) == 4
    assert lineups.rotation(CORE_H, past[:2]) is None          # мало истории
    assert lineups.decide(4, 0, 3) == ('П2', 'П1')
    assert lineups.decide(0, 3, 3) == ('П1', 'П2')
    assert lineups.decide(2, 0, 3) is None


def test_job_records_signal_and_inversion(tmp_path):
    lineups.set_path(str(tmp_path / 'l.json'))
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    req = make_request(CORE_H[:6] + [1, 2, 3, 4, 5], CORE_A)   # хозяева без 5 игроков основы
    n = lineups.lineups_job(request=req, get_odds=lambda f: ODDS, now=NOW)
    assert n == 2
    log = lineups.recent_log()
    assert log[-1]['r_home'] == 5 and log[-1]['r_away'] == 0
    import sqlite3
    rows = sqlite3.connect(str(tmp_path / 'clv.db')).execute(
        "SELECT source, selection, odds_taken FROM clv_picks ORDER BY source").fetchall()
    assert rows == [('paper_lineup', 'П2', 2.70), ('paper_lineup_inv', 'П1', 2.45)]
    assert lineups.lineups_job(request=req, get_odds=lambda f: ODDS, now=NOW) == 0   # матч уже обработан
    assert 'составы' in clv_tracker.build_report(7, now=datetime(2030, 1, 6, tzinfo=timezone.utc)).lower()


def test_no_lineups_yet_and_window(tmp_path):
    lineups.set_path(str(tmp_path / 'l.json'))
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    req = make_request([], [])
    assert lineups.lineups_job(request=req, get_odds=lambda f: ODDS, now=NOW) == 0
    assert lineups.recent_log() == []                                # не помечен, попробуем позже
    req = make_request(CORE_H[:5], CORE_A)
    early = datetime(2030, 1, 5, 12, 0, tzinfo=timezone.utc)        # за 6 часов — рано
    assert lineups.lineups_job(request=req, get_odds=lambda f: ODDS, now=early) == 0
