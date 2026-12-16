# -*- coding: utf-8 -*-
"""Приложение показывает ставки всех лиг бота (LM + рыночные), а не только 7 лиг LM. Без сети."""
import botcore.lm_helpers as lh
import botcore.strat_combined as sc
from botcore import clv_tracker


def _setup(monkeypatch):
    monkeypatch.setattr(lh.Config, 'LINE_MOVEMENT_LEAGUE_IDS', [39, 197], raising=False)
    monkeypatch.setattr(lh.Config, 'MARKET_LEAGUE_IDS', [39, 848], raising=False)
    monkeypatch.setattr(lh, '_lm_known_fixture_ids', lambda: set())


def test_market_league_visible_in_app_not_in_lm(monkeypatch):
    _setup(monkeypatch)
    uecl = {'league_id': 848, 'fixture_id': 1}
    greek = {'league_id': 197, 'fixture_id': 2}
    other = {'league_id': 999, 'fixture_id': 3}
    assert lh.app_filter([uecl, greek, other]) == [uecl, greek]
    assert lh.lm_filter([uecl, greek, other]) == [greek]


def test_old_record_without_league_id_by_name(monkeypatch):
    _setup(monkeypatch)
    monkeypatch.setitem(lh.Config.LEAGUE_NAMES, 848, 'UEFA Europa Conference League')
    rec = {'league': 'UEFA Europa Conference League', 'fixture_id': 7}
    assert lh.app_filter([rec]) == [rec]
    assert lh.lm_filter([rec]) == []


def test_market_picks_get_league_id(monkeypatch):
    def pick(m):
        return [{'fixture_id': 5, 'source': 'value',
                 'best_bet': {'label': 'П1', 'ev': 3.0, 'market_anchored': True}}]
    monkeypatch.setattr(sc, 'find_value_matches', pick)
    monkeypatch.setattr(sc, 'find_tm25_matches', lambda m: [])
    monkeypatch.setattr(sc, 'find_top_matches', lambda m: [])
    monkeypatch.setattr(sc.Config, 'MARKET_ANCHOR_ENABLED', True, raising=False)
    monkeypatch.setattr(sc.Config, 'MARKET_LEAGUE_IDS', [848], raising=False)
    raw = [{'fixture': {'id': 5}, 'league': {'id': 848}}]
    picks = sc.find_market_picks(raw)
    assert picks[0]['league_id'] == 848


def test_clv_by_fixture(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    match = {'fixture_id': 11, 'home': 'A', 'away': 'B', 'league': 'L', 'match_time': ''}
    assert clv_tracker.record_pick(match, source='value',
                                   best_bet={'type': 'П1', 'label': 'П1', 'odds': 2.1})
    with clv_tracker._conn() as c:
        c.execute("UPDATE clv_picks SET clv=4.5, close_odds=2.0, close_source='Pinnacle', close_final=1")
    out = clv_tracker.clv_by_fixture([11, 12, None, 'x'])
    assert out[11]['clv'] == 4.5 and out[11]['close_source'] == 'Pinnacle'
    assert 12 not in out
