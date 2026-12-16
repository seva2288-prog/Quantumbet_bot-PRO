# -*- coding: utf-8 -*-
import pytest

from botcore.market import devig, fair_probabilities, best_price, pick_best_bet, evaluate_selections


def bm(home, draw, away, over=0, under=0, x1=0, x2=0):
    return {'home': home, 'draw': draw, 'away': away, '1x': x1, 'x2': x2,
            'over25': over, 'under25': under, 'btts_yes': 0, 'btts_no': 0}


def test_devig_sums_to_one_and_shrinks_longshot():
    odds = [1.50, 4.20, 7.50]
    p_pow = devig(odds)
    p_prop = devig(odds, method='proportional')
    assert sum(p_pow) == pytest.approx(1.0)
    assert sum(p_prop) == pytest.approx(1.0)
    # степенной метод снимает больше маржи с аутсайдера, чем пропорциональный
    assert p_pow[2] < p_prop[2]
    assert p_pow[0] > p_prop[0]


def test_devig_rejects_bad_odds():
    assert devig([1.9, 0, 2.0]) is None
    assert devig([]) is None


def test_pinnacle_is_preferred_over_consensus():
    data = {'all_bookmakers': {
        'Pinnacle': bm(2.00, 3.60, 3.90),
        'Bet365': bm(1.80, 3.80, 4.50),
        'Unibet': bm(1.80, 3.80, 4.50),
    }}
    fair = fair_probabilities(data)
    assert fair['1x2']['source'] == 'Pinnacle'
    assert fair['1x2']['probs']['home'] == pytest.approx(devig([2.00, 3.60, 3.90])[0])


def test_consensus_needs_three_bookmakers():
    two = {'all_bookmakers': {'A': bm(2, 3.5, 4), 'B': bm(2.1, 3.4, 3.8)}}
    assert '1x2' not in fair_probabilities(two)
    three = {'all_bookmakers': {'A': bm(2, 3.5, 4), 'B': bm(2.1, 3.4, 3.8), 'C': bm(2.05, 3.5, 3.9)}}
    assert fair_probabilities(three)['1x2']['source'] == 'consensus(3)'


def test_best_price_drops_stale_outlier():
    data = {'all_bookmakers': {
        'A': bm(2.00, 3.5, 4), 'B': bm(2.02, 3.5, 4), 'C': bm(2.05, 3.5, 4), 'Stale': bm(2.80, 3.5, 4)}}
    odds, name = best_price(data, 'home')
    assert (odds, name) == (2.05, 'C')


def test_pick_best_bet_finds_edge_against_pinnacle():
    # Pinnacle: П1 ~ 0.49 справедливо; у Soft П1 = 2.20 -> перевес ~ 8%
    data = {'all_bookmakers': {
        'Pinnacle': bm(2.00, 3.60, 3.90),
        'Soft': bm(2.20, 3.40, 3.60),
        'Other': bm(1.95, 3.50, 3.80),
    }}
    bet = pick_best_bet(data)
    assert bet['label'] == 'П1'
    assert bet['bookmaker'] == 'Soft'
    assert bet['odds'] == 2.20
    assert 2 <= bet['edge'] <= 15
    assert bet['prob_source'] == 'Pinnacle'


def test_no_bet_when_no_edge():
    data = {'all_bookmakers': {
        'Pinnacle': bm(2.00, 3.60, 3.90),
        'Soft': bm(1.95, 3.40, 3.70),
        'Other': bm(1.90, 3.50, 3.80),
    }}
    assert pick_best_bet(data) is None


def test_huge_edge_is_treated_as_error():
    data = {'all_bookmakers': {
        'Pinnacle': bm(2.00, 3.60, 3.90),
        'Typo': bm(2.00, 3.60, 9.00),
    }}
    # 9.00 при справедливых ~3.9 -> перевес > 100%, не ставка
    assert pick_best_bet(data) is None


def test_totals_and_double_chance():
    data = {'all_bookmakers': {
        'Pinnacle': bm(2.00, 3.60, 3.90, over=1.90, under=1.98, x1=1.30, x2=1.85),
        'Soft': bm(1.95, 3.5, 3.8, over=2.10, under=1.80, x1=1.28, x2=1.80),
    }}
    rows = {r['label']: r for r in evaluate_selections(data, {'ТБ 2.5': 0.55})}
    assert rows['ТБ 2.5']['odds'] == 2.10
    assert rows['ТБ 2.5']['model_prob'] == 55.0
    p_fair = devig([1.90, 1.98])[0]
    assert rows['ТБ 2.5']['edge'] == pytest.approx((p_fair * 2.10 - 1) * 100, abs=0.01)
    assert rows['1X']['prob'] == pytest.approx(rows['П1']['prob'] + rows['X']['prob'], abs=0.2)
