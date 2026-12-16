# -*- coding: utf-8 -*-
"""find_top_matches в рыночном режиме: без сети, все внешние вызовы подменены."""
import pytest
import requests

import botcore.strat_top as st
import botcore.analysis as an


def bm(home, draw, away, x1=0, x2=0, over=0, under=0):
    return {'home': home, 'draw': draw, 'away': away, '1x': x1, 'x2': x2,
            'over25': over, 'under25': under, 'btts_yes': 0, 'btts_no': 0}


def make_match(fid, books):
    return {
        'fixture': {'id': fid, 'date': '2026-12-20T15:00:00+00:00'},
        'teams': {'home': {'id': 1, 'name': f'Home{fid}'}, 'away': {'id': 2, 'name': f'Away{fid}'}},
        'league': {'id': 39, 'name': 'Premier League'},
        'factors': {'home_form': {'form': 'WWDLW', 'goals_avg': 1.8, 'conceded_avg': 0.9},
                    'away_form': {'form': 'LDLWL', 'goals_avg': 1.0, 'conceded_avg': 1.6}},
        '_preloaded_preds': {'home_win': 0.5, 'draw': 0.25, 'away_win': 0.25},
        '_preloaded_odds': {'all_bookmakers': books},
    }


@pytest.fixture
def offline(monkeypatch):
    def no_net(*a, **k):
        raise AssertionError('сетевой запрос в тесте')
    monkeypatch.setattr(requests.Session, 'request', no_net)
    api = st.football_api
    monkeypatch.setattr(api, 'get_standings', lambda *a, **k: {})
    monkeypatch.setattr(api, 'get_head_to_head', lambda *a, **k: None)
    monkeypatch.setattr(api, 'get_match_odds', lambda *a, **k: None)
    monkeypatch.setattr(st.storage, 'load_bank', lambda: 1000.0)
    monkeypatch.setattr(st.storage, 'autobet_load_all', lambda: [])
    monkeypatch.setattr(st, 'send_telegram', lambda *a, **k: None, raising=False)
    an._CLV_CACHE.clear()
    monkeypatch.setattr(st.Config, 'MARKET_ANCHOR_ENABLED', True, raising=False)
    monkeypatch.setattr(st.Config, 'LLM_ENABLED', False, raising=False)
    monkeypatch.setattr(st.Config, 'X2_ENABLED', False, raising=False)
    monkeypatch.setattr(st.Config, 'PROB_MIN_70', 50, raising=False)


def test_picks_real_odds_value_bet(offline):
    # П1 у Pinnacle 1.80 (вероятность ~0.54), у Soft 1.95 -> перевес ~ 5-6%.
    # 1X у Soft 1.42 тоже с перевесом, но дешевле MIN_ODDS_1X (1.70) и пропускается.
    books = {'Pinnacle': bm(1.80, 3.80, 4.60, x1=1.25, x2=2.05),
             'Soft': bm(1.95, 3.60, 4.20, x1=1.42, x2=1.95),
             'Other': bm(1.78, 3.70, 4.50, x1=1.24, x2=2.00)}
    out = st.find_top_matches([make_match(101, books)])
    assert len(out) == 1
    bb = out[0]['best_bet']
    assert bb['label'] == 'П1'
    assert bb['odds'] == 1.95 and bb['bookmaker'] == 'Soft'
    assert bb['market_anchored'] and bb['prob_source'] == 'Pinnacle'
    assert 2 <= bb['ev'] <= 15
    assert bb['stake'] > 0


def test_no_edge_no_bet(offline):
    books = {'Pinnacle': bm(2.00, 3.60, 3.90, x1=1.30, x2=1.85),
             'Soft': bm(1.95, 3.50, 3.80, x1=1.27, x2=1.80),
             'Other': bm(1.97, 3.55, 3.85, x1=1.28, x2=1.83)}
    assert st.find_top_matches([make_match(102, books)]) == []


def test_no_odds_no_bet(offline):
    m = make_match(103, {})
    m['_preloaded_odds'] = None
    assert st.find_top_matches([m]) == []


def test_old_mode_still_runs(offline, monkeypatch):
    monkeypatch.setattr(st.Config, 'MARKET_ANCHOR_ENABLED', False, raising=False)
    books = {'Pinnacle': bm(1.80, 3.80, 4.60, x1=1.25, x2=2.05)}
    out = st.find_top_matches([make_match(104, books)])
    for m in out:
        assert not m['best_bet'].get('market_anchored')
