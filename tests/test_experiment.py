# -*- coding: utf-8 -*-
"""Экспериментальная лига: видна в приложении, но считается отдельно от остальных."""
import pytest

from app.config import Config
from botcore import clv_tracker, experiment, live_probable as lp, strategy_auto as sa
from botcore import strat_combined as sc
from botcore.late85 import league_ids as late_ids
from botcore.lm_helpers import _app_league_ids


@pytest.fixture(autouse=True)
def files(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    sa.set_path(str(tmp_path / 'sa.json'))
    yield
    clv_tracker._db_path = None
    sa.set_path(None)


def _m(fid, lid):
    return {'fixture': {'id': fid, 'status': {'short': 'NS'}, 'date': '2030-01-01T13:00:00+00:00'},
            'league': {'id': lid, 'name': 'L'}, 'teams': {}}


def _pick(fid, src):
    return {'fixture_id': fid, 'home': 'A', 'away': 'B', 'league': 'Ligue 2', 'league_id': 187, 'source': src,
            'match_time': '01.01.2030 16:00', 'best_bet': {'type': '1x2', 'label': 'П1', 'odds': 2.1, 'prob': 50}}


def _sources():
    with clv_tracker._conn() as c:
        return [(r['fixture_id'], r['source']) for r in c.execute('SELECT * FROM clv_picks ORDER BY id')]


def test_league_in_app_but_not_in_main_strategies():
    assert 187 in Config.LEAGUES and 187 in _app_league_ids()
    assert 187 not in Config.MARKET_LEAGUE_IDS and 187 not in late_ids()
    assert Config.LEAGUE_COUNTRY[187][0] == 'Алжир'
    main, exp = experiment.split([_m(1, 39), _m(2, 187)])
    assert [m['fixture']['id'] for m in main] == [1] and [m['fixture']['id'] for m in exp] == [2]


def test_one_paper_record_per_match():
    market = lambda ms, leagues: [_pick(m['fixture']['id'], 'value') for m in ms if m['fixture']['id'] == 1]
    probable = lambda ms, exclude, leagues: [_pick(m['fixture']['id'], 'probable') for m in ms if m['fixture']['id'] == 2]
    ms = [_m(1, 187), _m(2, 187)]
    assert experiment.record_picks(ms, market, probable) == 2
    assert experiment.record_picks(ms, market, probable) == 0
    assert _sources() == [(1, 'paper_exp_dz2'), (2, 'paper_exp_dz2')]
    sa.set_mode('exp_dz2', 'off')
    assert experiment.record_picks([_m(3, 187)], market, probable) == 0


def test_market_picks_do_not_leak_into_main_paper(monkeypatch):
    """Value на бумаге: ставка эксперимента не должна записаться как paper_value."""
    sa.set_mode('value', 'paper')
    monkeypatch.setattr(sc, '_with_fresh_odds', lambda ms: ms)
    p = _pick(1, 'value')
    p['best_bet'].update(market_anchored=True, ev=5)
    monkeypatch.setattr(sc, 'find_value_matches', lambda ms: [p] if ms else [])
    monkeypatch.setattr(sc, 'find_tm25_matches', lambda ms: [])
    monkeypatch.setattr(sc, 'find_top_matches', lambda ms: [])
    assert [x['fixture_id'] for x in sc.find_market_picks([_m(1, 187)], leagues=[187])] == [1]
    assert _sources() == []
    assert sc.find_market_picks([_m(1, 187)]) == []


def test_live_counts_are_separate(monkeypatch):
    pk = {'ts': 1_900_000_000, 'minute': 60, 'period': '2H', 'odds': 1.5, 'prob': 70, 'edge': 5, 'result': 'won'}
    data = {'1': {'picks': {'П1': dict(pk)}}, '2': {'exp': True, 'picks': {'П1': dict(pk), '1X': dict(pk)}},
            '3': {'exp': 'exp_new', 'picks': {'П1': dict(pk), 'X2': dict(pk), '12': dict(pk)}}}
    monkeypatch.setattr(lp, '_load', lambda: data)
    assert lp.paper_report(30, now_ts=1_900_000_100)['n'] == 1
    assert lp.paper_report(30, now_ts=1_900_000_100, exp='exp_dz2')['n'] == 2
    assert lp.paper_report(30, now_ts=1_900_000_100, exp='exp_new')['n'] == 3
    assert len(sa.rows_for('exp_new_live')) == 3
    assert len(sa.rows_for('live_probable')) == 1 and len(sa.rows_for('exp_dz2_live')) == 2


def test_groups_have_own_counts():
    market = lambda ms, leagues: [_pick(m['fixture']['id'], 'value') for m in ms]
    assert experiment.record_picks([_m(1, 187), _m(2, 42)], market, lambda ms, exclude, leagues: []) == 2
    assert sorted(_sources()) == [(1, 'paper_exp_dz2'), (2, 'paper_exp_new')]
    main = set(Config.MARKET_LEAGUE_IDS) | set(Config.LINE_MOVEMENT_LEAGUE_IDS)
    assert not main & set(experiment.league_ids())
    assert not set(experiment.group_ids('exp_dz2')) & set(experiment.group_ids('exp_new'))
    assert all(i in Config.LEAGUE_COUNTRY for i in experiment.league_ids())


def test_cup_extra_time_settles_by_90_minutes():
    """Кубок: 1:1 после 90 минут и 2:1 в дополнительное время — ставка на П1 проиграла."""
    p = {**_pick(5, 'value'), 'match_time': '01.01.2026 16:00'}
    clv_tracker.record_pick(p, source='paper_exp_new')
    res = {'status': 'AET', 'is_final': True, 'goals': {'home': 2, 'away': 1}, 'goals90': {'home': 1, 'away': 1}}
    assert clv_tracker.settle_results(get_result=lambda fid: res) == 1
    with clv_tracker._conn() as c:
        assert c.execute('SELECT result FROM clv_picks').fetchone()['result'] == 'loss'


def test_israel_and_algeria_in_wide_group():
    assert {382, 383, 384, 496, 186, 514, 516} <= set(experiment.group_ids('exp_new'))
