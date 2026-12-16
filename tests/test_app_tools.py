# -*- coding: utf-8 -*-
"""Инструменты приложения: проверка кэфа, Келли, CLV по неделям, разборы, сигнал 85'. Без сети."""
from datetime import datetime

import pytest

from botcore import app_tools as at
from botcore import clv_tracker, late85


@pytest.fixture(autouse=True)
def tmp_files(tmp_path, monkeypatch):
    at.set_path('bankroll.json', str(tmp_path / 'bankroll.json'))
    at.set_path(at.REVIEWS_FILE, str(tmp_path / 'reviews.jsonl'))
    monkeypatch.setattr(at, '_bank', lambda: 1000.0)
    at._ODDS_CACHE.clear()
    yield
    at._paths.clear()


def odds_data(pin_home=2.0, pin_draw=3.6, pin_away=4.0):
    return {'all_bookmakers': {
        'Pinnacle': {'home': pin_home, 'draw': pin_draw, 'away': pin_away},
        'Bet365': {'home': 1.95, 'draw': 3.5, 'away': 3.9},
        'Marathonbet': {'home': 2.05, 'draw': 3.4, 'away': 3.8},
    }}


def test_kelly_stake():
    # p=0.55, o=2.0: f*=0.10 -> 1/4 Келли = 2.5% банка
    assert at.kelly_stake(0.55, 2.0, 1000, 0.25, 5) == 25.0
    assert at.kelly_stake(0.45, 2.0, 1000) == 0.0                  # нет перевеса
    assert at.kelly_stake(0.9, 2.0, 1000, 1.0, 5) == 50.0          # потолок 5% банка


def test_odds_check_verdicts():
    calls = []
    fetch = lambda fid: calls.append(fid) or odds_data()
    good = at.odds_check(10, 'П1', '2,30', fetch=fetch)
    assert good['verdict'] == 'bet' and good['source'] == 'Pinnacle'
    assert 45 < good['prob'] < 50 and good['edge'] > 2 and good['stake'] > 0
    bad = at.odds_check(10, 'П1', 1.80, fetch=fetch)
    assert bad['verdict'] == 'no' and bad['stake'] == 0
    assert calls == [10]                                            # линия кэшируется
    assert 'error' in at.odds_check(10, 'XYZ', 2.0, fetch=fetch)
    assert 'error' in at.odds_check(10, 'П1', 'abc', fetch=fetch)
    assert 'error' in at.odds_check(11, 'П1', 2.0, fetch=lambda fid: None)


def test_bankroll_save_and_clamp():
    s = at.save_bankroll({'kelly_fraction': 5, 'max_pct': 0.1, 'min_edge': 3})
    assert s['kelly_fraction'] == 1.0 and s['max_pct'] == 0.5 and s['min_edge'] == 3.0
    with pytest.raises(ValueError):
        at.save_bankroll({'kelly_fraction': 'x'})


def test_upcoming_fixtures_filters_started():
    now = datetime(2026, 12, 16, 12, 0)
    ts = (now - datetime(1970, 1, 1)).total_seconds()

    def gm(lid, date):
        return [{'fixture': {'id': lid * 10 + 1, 'timestamp': ts + 3600, 'status': {'short': 'NS'}},
                 'teams': {'home': {'name': 'H'}, 'away': {'name': 'A'}}, 'league': {'id': lid, 'name': 'L'}},
                {'fixture': {'id': lid * 10 + 2, 'timestamp': ts - 60, 'status': {'short': '1H'}},
                 'teams': {}, 'league': {'id': lid}}]
    out = at.upcoming_fixtures(get_matches=gm, now=now, league_ids=[39, 848])
    assert [x['fixture_id'] for x in out] == [391, 8481]
    assert out[0]['time'] == '16.12 16:00'


def test_clv_weekly(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    with clv_tracker._conn() as c:
        for i, (d, src, clv) in enumerate([('2026-12-07 10:00:00', 'value', 3.0),
                                           ('2026-12-09 10:00:00', 'value', -1.0),
                                           ('2026-12-15 10:00:00', 'line_movement', 2.0),
                                           ('2026-12-16 10:00:00', '70_percent', None)]):
            c.execute("INSERT INTO clv_picks (created_at, source, fixture_id, selection, odds_taken, clv)"
                      " VALUES (?,?,?,?,?,?)", (d, src, i + 1, 'П1', 2.0, clv))
    r = at.clv_weekly(12, now=datetime(2026, 12, 16))
    assert r['weeks'] == ['2026-12-07', '2026-12-14']
    assert r['by_week']['2026-12-07']['avg_clv'] == 1.0
    assert r['by_strategy']['Value']['weeks'] == {'2026-12-07': 1.0, '2026-12-14': None}
    assert r['total']['n'] == 4 and r['total']['n_clv'] == 3


def test_reviews_store():
    assert at.add_review('Разбор 1', title='A')
    assert at.add_review('Отчёт', kind='report')
    assert not at.add_review('   ')
    items = at.list_reviews()
    assert [i['text'] for i in items] == ['Отчёт', 'Разбор 1']
    assert [i['text'] for i in at.list_reviews(kind='claude')] == ['Разбор 1']


def test_late85_signals_and_text(tmp_path, monkeypatch):
    late85.set_path(str(tmp_path / 'l85.json'))
    late85._save({
        '1': {'home': 'H', 'away': 'A', 'date': '2026-12-16', 'signal': True, 'fav': 'home',
              'fav_state': 'level', 'at85': {'min': 85, 'score': [1, 1], 'line': '2.5', 'over': 2.6}, 'ft': [2, 1]},
        '2': {'home': 'X', 'away': 'Y', 'date': '2026-12-16', 'signal': False,
              'at85': {'min': 85, 'score': [1, 0], 'line': '1.5', 'over': 3.0}},
    })
    try:
        r = at.late85_signals(2, now=datetime(2026, 12, 16, 22))
        assert r['threshold'] == 2.4
        assert [s['fixture_id'] for s in r['signals']] == ['1']
        assert r['signals'][0]['value'] and r['signals'][0]['late_goal'] is True
        txt = at.late85_signal_text(late85._load()['1'])
        assert 'СИГНАЛ' in txt and '2.60' in txt and 'ничья' in txt
    finally:
        late85.set_path(None)
