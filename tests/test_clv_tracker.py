# -*- coding: utf-8 -*-
"""Учёт CLV: запись ставки, закрывающая линия Pinnacle, результат и отчёт. Без сети."""
from datetime import datetime, timedelta, timezone

import pytest

from botcore import clv_tracker as ct

UTC = timezone.utc


def bm(home, draw, away, over=0, under=0):
    return {'home': home, 'draw': draw, 'away': away, '1x': 0, 'x2': 0,
            'over25': over, 'under25': under, 'btts_yes': 0, 'btts_no': 0}


@pytest.fixture
def db(tmp_path):
    ct.set_db_path(str(tmp_path / 'clv.db'))
    yield
    ct._db_path = None


def pick(fid, label, typ, odds, kickoff_msk, source='line_movement', league='Premier League'):
    return {'fixture_id': fid, 'home': f'H{fid}', 'away': f'A{fid}', 'league': league,
            'match_time': kickoff_msk, 'source': source,
            'best_bet': {'label': label, 'type': typ, 'odds': odds, 'bookmaker': 'Bet365'}}


def test_normalize_selection():
    assert ct.normalize_selection('lm_2', 'П2 📉') == 'П2'
    assert ct.normalize_selection('lm_x2', 'X2 📈') == 'X2'
    assert ct.normalize_selection('under', 'ТМ 2.5') == 'ТМ 2.5'
    assert ct.normalize_selection('П1', 'П1 (пара, оба ↑)') == 'П1'
    assert ct.normalize_selection('weird', 'Фора -1') is None


def test_record_is_deduplicated(db):
    m = pick(1, 'П1 📉', 'lm_1', 2.10, '20.12.2026 18:00')
    assert ct.record_pick(m) is True
    assert ct.record_pick(m) is False                      # повтор того же сигнала
    assert ct.record_pick(m, source='dc_pair') is True     # другая стратегия — отдельная запись
    assert ct.record_pick(pick(2, 'Фора', 'handicap', 2.0, '20.12.2026 18:00')) is False


def test_closing_line_clv_settle_and_report(db):
    # матч в 18:00 МСК = 15:00 UTC
    kick = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)
    ct.record_pick(pick(10, 'П1 📉', 'lm_1', 2.20, '20.12.2026 18:00'), now=kick - timedelta(hours=8))
    ct.record_pick(pick(11, 'ТМ 2.5', 'under', 1.80, '20.12.2026 18:00', source='value',
                        league='Serie A'), now=kick - timedelta(hours=8))

    odds = {
        10: {'all_bookmakers': {'Pinnacle': bm(2.00, 3.60, 3.90), 'Bet365': bm(1.95, 3.50, 3.80)}},
        11: {'all_bookmakers': {'Pinnacle': bm(0, 0, 0, over=1.95, under=1.95)}},
    }
    calls = []

    def fetch(fid):
        calls.append(fid)
        return odds[fid]

    # рано: за 5 часов до старта линию не трогаем
    assert ct.capture_closing(now=kick - timedelta(hours=5), fetch=fetch) == 0
    assert calls == []
    # в окне: замер
    assert ct.capture_closing(now=kick - timedelta(minutes=30), fetch=fetch) == 2
    # после старта — замер фиксируется как закрывающий, запросов нет
    calls.clear()
    assert ct.capture_closing(now=kick + timedelta(minutes=1), fetch=fetch) == 0
    assert calls == []

    with ct._conn() as c:
        rows = {r['fixture_id']: dict(r) for r in c.execute('SELECT * FROM clv_picks')}
    p_home = 1 / 2.00 / (1 / 2.00 + 1 / 3.60 + 1 / 3.90)   # для оценки: power-devig близок
    assert rows[10]['close_source'] == 'Pinnacle'
    assert rows[10]['close_odds'] == 2.00
    assert rows[10]['close_final'] == 1
    assert abs(rows[10]['clv'] - (2.20 * rows[10]['close_prob'] - 1) * 100) < 0.01
    assert rows[10]['close_prob'] > p_home                  # фаворит после степенного метода
    assert rows[10]['clv'] > 0
    assert abs(rows[11]['close_prob'] - 0.5) < 1e-6
    assert rows[11]['clv'] == pytest.approx(-10.0)

    results = {10: {'status': 'FT', 'is_final': True, 'goals': {'home': 2, 'away': 1}},
               11: {'status': 'FT', 'is_final': True, 'goals': {'home': 2, 'away': 1}}}
    assert ct.settle_results(now=kick + timedelta(hours=3), get_result=results.get) == 2

    text = ct.build_report(days=7, now=kick + timedelta(days=1))
    assert 'Ставок: <b>2</b>' in text
    assert 'Pinnacle: 2' in text
    assert 'line_movement' in text and 'value' in text and 'Serie A' in text
    assert 'ROI (1 ед.): <b>+10.0%</b>' in text              # (+1.20 − 1) / 2
    assert 'Обогнали линию: <b>1 из 2 (50%)</b>' in text
    assert 'выводы делать рано' in text


def test_postponed_is_void(db):
    ct.record_pick(pick(20, 'П2 📉', 'lm_2', 3.0, '20.12.2026 18:00'))
    now = datetime(2026, 12, 21, tzinfo=UTC)
    assert ct.settle_results(now=now, get_result=lambda fid: {'status': 'PST', 'is_final': False}) == 1
    with ct._conn() as c:
        r = c.execute('SELECT result, profit FROM clv_picks').fetchone()
    assert (r['result'], r['profit']) == ('void', 0.0)


def test_empty_report(db):
    assert 'нет' in ct.build_report(7, now=datetime(2026, 12, 21, tzinfo=UTC))
