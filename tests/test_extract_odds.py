# -*- coding: utf-8 -*-
from botcore.football_api import FootballAPI


def _bet(name, values):
    return {'name': name, 'values': [{'value': v, 'odd': str(o)} for v, o in values]}


def test_totals_only_line_2_5_and_no_half_markets():
    api = FootballAPI.__new__(FootballAPI)
    odds = api._extract_best_odds([{
        'bookmaker': {'name': 'Pinnacle'},
        'bets': [
            _bet('Match Winner', [('Home', 2.0), ('Draw', 3.6), ('Away', 3.9)]),
            _bet('Second Half Winner', [('Home', 2.6), ('Draw', 2.4), ('Away', 4.5)]),
            _bet('Goals Over/Under', [('Over 1.5', 1.30), ('Under 1.5', 3.40),
                                      ('Over 2.5', 1.90), ('Under 2.5', 1.98),
                                      ('Over 3.5', 3.10), ('Under 3.5', 1.36)]),
            _bet('Goals Over/Under First Half', [('Over 2.5', 6.0), ('Under 2.5', 1.1)]),
            _bet('Both Teams Score', [('Yes', 1.75), ('No', 2.05)]),
            _bet('Both Teams Score - First Half', [('Yes', 4.5), ('No', 1.2)]),
        ],
    }])
    assert (odds['home_odds'], odds['draw_odds'], odds['away_odds']) == (2.0, 3.6, 3.9)
    assert (odds['over_odds'], odds['under_odds']) == (1.90, 1.98)
    assert (odds['btts_yes'], odds['btts_no']) == (1.75, 2.05)
    pin = odds['all_bookmakers']['Pinnacle']
    assert (pin['over25'], pin['under25']) == (1.90, 1.98)
    assert (pin['btts_yes'], pin['btts_no']) == (1.75, 2.05)
