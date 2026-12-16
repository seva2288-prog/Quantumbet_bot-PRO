# -*- coding: utf-8 -*-
"""Подключение рыночных стратегий к /update и исправления загрузки кэфов. Без сети."""
import botcore.strat_combined as sc
from botcore.football_api import FootballAPI


def mk(fid, source, ev, market=True):
    return {'fixture_id': fid, 'home': f'H{fid}', 'away': f'A{fid}', 'source': source,
            '_preloaded_odds': {'x': 1},
            'best_bet': {'label': 'П1', 'type': 'П1', 'odds': 2.0, 'ev': ev,
                         'odds_updated': True, 'market_anchored': market}}


def test_one_bet_per_match_best_edge_and_lm_first(monkeypatch):
    monkeypatch.setattr(sc, 'find_value_matches', lambda m: [mk(1, 'value', 4.0), mk(2, 'value', 3.0)])
    monkeypatch.setattr(sc, 'find_tm25_matches', lambda m: [mk(1, 'tm25_standard', 6.0),
                                                             mk(4, 'tm25_standard', 9.0, market=False)])
    monkeypatch.setattr(sc, 'find_top_matches', lambda m: [mk(3, '70_percent', 2.5), mk(5, '70_percent', 5.0)])
    monkeypatch.setattr(sc.Config, 'MARKET_ANCHOR_ENABLED', True, raising=False)
    monkeypatch.setattr(sc.Config, 'MARKET_MAX_PICKS', 10, raising=False)

    picks = sc.find_market_picks([], exclude=[{'fixture_id': 5}])   # 5 уже взят Line Movement
    assert [(p['fixture_id'], p['source']) for p in picks] == [(1, 'tm25_standard'), (2, 'value'),
                                                               (3, '70_percent')]
    assert all('_preloaded_odds' not in p for p in picks)            # 4 — не рыночная, отброшена

    monkeypatch.setattr(sc.Config, 'MARKET_MAX_PICKS', 1, raising=False)
    assert len(sc.find_market_picks([])) == 1


def test_off_without_market_anchor(monkeypatch):
    monkeypatch.setattr(sc.Config, 'MARKET_ANCHOR_ENABLED', False, raising=False)
    monkeypatch.setattr(sc, 'find_value_matches', lambda m: 1 / 0)
    assert sc.find_market_picks([]) == []


def test_update_persists_lm_and_market_picks(monkeypatch):
    monkeypatch.setattr(sc, 'snapshot_odds_for_upcoming', lambda *a, **k: 0)
    monkeypatch.setattr(sc, 'find_line_movement_matches', lambda m: [mk(9, 'line_movement', 0)])
    monkeypatch.setattr(sc, 'find_market_picks', lambda m, exclude=(): [mk(1, 'value', 4.0)])
    saved = []
    monkeypatch.setattr(sc, '_persist_lm_picks', lambda p: saved.extend(p) or p)
    out = sc.find_top_matches_with_tm25([])
    assert [p['source'] for p in out] == ['line_movement', 'value']
    assert [p['fixture_id'] for p in saved] == [9, 1]


def test_match_odds_reads_bookmakers_inside_response(monkeypatch):
    api = FootballAPI.__new__(FootballAPI)

    class NoCache:
        def get(self, *a, **k): return None
        def set(self, *a, **k): pass
    api.cache = NoCache()
    api._make_request = lambda ep, params=None: {'response': [{
        'fixture': {'id': 7},
        'bookmakers': [{'bookmaker': {'name': 'Pinnacle'}, 'bets': [
            {'name': 'Match Winner', 'values': [{'value': 'Home', 'odd': '2.0'},
                                                {'value': 'Draw', 'odd': '3.6'},
                                                {'value': 'Away', 'odd': '3.9'}]}]}],
    }]}
    odds = api.get_match_odds(7)
    assert odds['all_bookmakers']['Pinnacle']['home'] == 2.0


def test_league_batch_is_paginated(monkeypatch):
    api = FootballAPI.__new__(FootballAPI)

    class NoCache:
        def get(self, *a, **k): return None
        def set(self, *a, **k): pass
    api.cache = NoCache()

    def req(ep, params=None):
        page = params['page']
        return {'paging': {'current': page, 'total': 2}, 'response': [{
            'fixture': {'id': 100 + page},
            'bookmakers': [{'bookmaker': {'name': 'Pinnacle'}, 'bets': [
                {'name': 'Match Winner', 'values': [{'value': 'Home', 'odd': '2.0'}]}]}]}]}
    api._make_request = req
    assert sorted(api.get_odds_batch_for_league(39, '2026-12-20')) == [101, 102]
