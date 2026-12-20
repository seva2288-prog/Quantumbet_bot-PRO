# -*- coding: utf-8 -*-
"""Пары DC в бумаге, поздний скан, лучший кэф с форой ±0.5. Без сети."""
import sqlite3

import pytest

from botcore import clv_tracker, line_watch, market


@pytest.fixture(autouse=True)
def tmp_db(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    yield
    clv_tracker._db_path = None


def line(**soft):
    books = {'Pinnacle': {'home': 2.0, 'draw': 3.6, 'away': 4.0, 'over25': 1.9, 'under25': 1.95},
             'Bet365': {'home': 1.95, 'draw': 3.5, 'away': 3.9, 'over25': 1.85, 'under25': 1.9}}
    books['1xBet'] = {'home': 1.97, 'draw': 3.5, 'away': 3.8, 'over25': 1.86, 'under25': 1.9, **soft}
    return {'all_bookmakers': books}


# ---------- лучший кэф с равной форой ----------
def test_best_price_uses_handicap_equivalent():
    odds, book = market.best_price(line(ah_h_m05=2.04), 'home')
    assert odds == 2.04 and book == '1xBet · фора 1 (−0.5)'


def test_best_price_main_market_when_higher_or_disabled():
    assert market.best_price(line(ah_h_m05=1.9), 'home') == (2.0, 'Pinnacle')
    assert market.best_price(line(ah_h_m05=2.04), 'home', equivalents=False) == (2.0, 'Pinnacle')
    data = line(ah_a_p05=9.0)
    data['all_bookmakers']['Pinnacle']['x2'] = 1.8
    data['all_bookmakers']['Bet365']['x2'] = 1.75
    data['all_bookmakers']['1xBet']['x2'] = 1.76
    assert market.best_price(data, 'x2') == (1.8, 'Pinnacle')           # устаревшая цена отбрасывается


def test_equivalent_creates_edge():
    data = line(ah_h_m05=2.12)
    row = market.pick_best_bet(data)
    assert row['label'] == 'П1' and row['bookmaker'].startswith('1xBet') and row['edge'] >= 2


# ---------- поздний скан ----------
def rec():
    return {'fid': 77, 'home': 'H', 'away': 'A', 'league': 'League One'}


def test_late_pick_records_once_inside_window():
    calls = []
    record = lambda m, source, best_bet: calls.append((m, source, best_bet)) or True
    r, now, kick = rec(), 1_000_000, 1_000_000 + 2 * 3600
    row = line_watch.late_pick(line(home=2.12), r, kick, now, record=record)
    assert row['label'] == 'П1' and calls[0][1] == 'paper_late_value'
    assert calls[0][0]['fixture_id'] == 77 and len(calls[0][0]['match_time']) == 16
    assert line_watch.late_pick(line(home=2.12), r, kick, now + 600, record=record) is None   # одна на матч
    assert len(calls) == 1


def test_late_pick_skips_outside_window_or_without_edge():
    record = lambda *a, **k: True
    now = 1_000_000
    assert line_watch.late_pick(line(home=2.12), rec(), now + 5 * 3600, now, record=record) is None
    assert line_watch.late_pick(line(home=2.12), rec(), now - 60, now, record=record) is None
    assert line_watch.late_pick(line(), rec(), now + 3600, now, record=record) is None


def test_late_pick_needs_pinnacle():
    data = line(home=2.12)
    del data['all_bookmakers']['Pinnacle']
    data['all_bookmakers']['Marathonbet'] = {'home': 1.9, 'draw': 3.5, 'away': 4.0}
    assert line_watch.late_pick(data, rec(), 1_003_600, 1_000_000, record=lambda *a, **k: True) is None


def test_late_pick_goes_to_paper(tmp_path):
    r = rec()
    assert line_watch.late_pick(line(home=2.12), r, 1_800_000_000 + 3600, 1_800_000_000)
    with clv_tracker._conn() as c:
        row = c.execute("SELECT source, selection, bookmaker FROM clv_picks").fetchone()
    assert tuple(row) == ('paper_late_value', 'П1', '1xBet')


# ---------- пары DC в бумагу ----------
def test_old_dc_pair_records_move_to_paper(tmp_path):
    path = str(tmp_path / 'old.db')
    clv_tracker.set_db_path(path)
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO clv_picks (created_at, source, fixture_id, selection, odds_taken)"
                  " VALUES ('2026-12-18 10:00:00', 'dc_pair', 1, 'X2', 1.5)")
    clv_tracker.set_db_path(path)          # при старте процесса
    with clv_tracker._conn() as c:
        assert [r[0] for r in c.execute("SELECT source FROM clv_picks")] == ['paper_dc_pair']
