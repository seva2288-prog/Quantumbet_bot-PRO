# -*- coding: utf-8 -*-
"""value и ТМ 2.5 в рыночном режиме: без сети, внешние вызовы подменены."""
import pytest
import requests

import botcore.strat_top as st
import botcore.strat_value as sv
import botcore.analysis as an


def bm(home, draw, away, x1=0, x2=0, over=0, under=0):
    return {'home': home, 'draw': draw, 'away': away, '1x': x1, 'x2': x2,
            'over25': over, 'under25': under, 'btts_yes': 0, 'btts_no': 0}


def make_match(fid, books, home_form=None, away_form=None):
    return {
        'fixture': {'id': fid, 'date': '2026-12-20T15:00:00+00:00'},
        'teams': {'home': {'id': 1, 'name': f'Home{fid}'}, 'away': {'id': 2, 'name': f'Away{fid}'}},
        'league': {'id': 39, 'name': 'Premier League'},
        'factors': {'home_form': home_form or {'form': 'WWDLW', 'goals_avg': 1.8, 'conceded_avg': 0.9},
                    'away_form': away_form or {'form': 'LDLWL', 'goals_avg': 1.0, 'conceded_avg': 1.6}},
        '_preloaded_preds': {'home_win': 0.5, 'draw': 0.25, 'away_win': 0.25},
        '_preloaded_odds': {'all_bookmakers': books},
    }


@pytest.fixture
def offline(monkeypatch):
    def no_net(*a, **k):
        raise AssertionError('сетевой запрос в тесте')
    monkeypatch.setattr(requests.Session, 'request', no_net)
    api = st.football_api
    for name in ('get_standings', 'get_head_to_head', 'get_match_odds', 'get_match_statistics',
                 'get_predictions'):
        monkeypatch.setattr(api, name, lambda *a, **k: None)
    monkeypatch.setattr(st.storage, 'load_bank', lambda: 1000.0)
    monkeypatch.setattr(st.storage, 'autobet_load_all', lambda: [])
    monkeypatch.setattr(st.storage, 'add_anomaly', lambda *a, **k: None, raising=False)
    an._CLV_CACHE.clear()
    for k, v in {'MARKET_ANCHOR_ENABLED': True, 'LLM_ENABLED': False, 'TM25_FORM_FILTER': False,
                 'TM25_H2H_FILTER': False, 'VALUE_MIN_XG_DIFF': 0.0}.items():
        monkeypatch.setattr(st.Config, k, v, raising=False)


def test_value_picks_real_price_above_fair(offline):
    # П2: Pinnacle 4.00 -> справедливо ~0.24; Soft 4.40 -> перевес ~ 6%
    books = {'Pinnacle': bm(1.95, 3.70, 4.00),
             'Soft': bm(1.90, 3.60, 4.40),
             'Other': bm(1.92, 3.65, 3.95)}
    out = sv.find_value_matches([make_match(201, books)])
    assert len(out) == 1
    bb = out[0]['best_bet']
    assert bb['type'] == 'П2' and bb['odds'] == 4.40 and bb['bookmaker'] == 'Soft'
    assert bb['market_anchored'] and 2 <= bb['ev'] <= 15


def test_value_no_edge_no_bet(offline):
    books = {'Pinnacle': bm(1.95, 3.70, 4.00),
             'Soft': bm(1.90, 3.60, 3.90),
             'Other': bm(1.92, 3.65, 3.95)}
    assert sv.find_value_matches([make_match(202, books)]) == []


def test_tm25_uses_market_under(offline):
    # ТМ 2.5: Pinnacle 1.70/2.25 -> справедливо ~0.58; Soft ТМ 1.85 -> перевес ~ 7%
    books = {'Pinnacle': bm(2.0, 3.5, 4.0, over=2.25, under=1.70),
             'Soft': bm(2.0, 3.5, 4.0, over=2.05, under=1.85),
             'Other': bm(2.0, 3.5, 4.0, over=2.20, under=1.72)}
    out = st.find_tm25_matches([make_match(301, books)])
    assert len(out) == 1
    bb = out[0]['best_bet']
    assert bb['type'] == 'under' and bb['odds'] == 1.85 and bb['market_anchored']
    assert 2 <= bb['ev'] <= 15
    assert bb['prob'] == pytest.approx(57.9, abs=1.0)


def test_tm25_no_template_odds(offline):
    # нет линии на тотал -> нет ставки (раньше подставлялся шаблон 1.95)
    books = {'Pinnacle': bm(2.0, 3.5, 4.0), 'Soft': bm(2.0, 3.5, 4.0)}
    assert st.find_tm25_matches([make_match(302, books)]) == []


def test_old_mode_still_runs(offline, monkeypatch):
    monkeypatch.setattr(st.Config, 'MARKET_ANCHOR_ENABLED', False, raising=False)
    books = {'Pinnacle': bm(1.95, 3.70, 4.00, over=2.25, under=1.70)}
    m = make_match(401, books)
    m['_preloaded_odds'].update({'home_odds': 1.95, 'draw_odds': 3.7, 'away_odds': 4.0, 'under_odds': 1.70})
    for out in (sv.find_value_matches([m]), st.find_tm25_matches([m])):
        for c in out:
            assert not c['best_bet'].get('market_anchored')
