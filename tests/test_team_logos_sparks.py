# -*- coding: utf-8 -*-
"""Эмблемы команд (название -> ID) и мини-графики линии Pinnacle для карточек. Без сети."""
import json

from botcore import line_watch, team_logos


def fx(lid, lname, home, hid, away, aid):
    return {'league': {'id': lid, 'name': lname},
            'teams': {'home': {'id': hid, 'name': home}, 'away': {'id': aid, 'name': away}}}


def test_remember_only_app_leagues(tmp_path):
    team_logos.set_path(str(tmp_path / 'logos.json'))
    try:
        n = team_logos.remember([fx(39, 'Premier League', 'Arsenal', 42, 'Chelsea', 49),
                                 fx(999, 'Other', 'Foo', 1, 'Bar', 2)], league_ids=[39])
        assert n == 3
        d = team_logos.load()
        assert d['teams'] == {'Arsenal': 42, 'Chelsea': 49}
        assert d['leagues'] == {'Premier League': 39}
        # повтор ничего не пишет, файл на диске совпадает
        assert team_logos.remember([fx(39, 'Premier League', 'Arsenal', 42, 'Chelsea', 49)], league_ids=[39]) == 0
        team_logos.set_path(str(tmp_path / 'logos.json'))
        assert json.load(open(tmp_path / 'logos.json'))['teams']['Arsenal'] == 42
        assert team_logos.load()['teams']['Chelsea'] == 49
    finally:
        team_logos.set_path(None)


def test_safe_remember_swallows_errors(tmp_path):
    team_logos.set_path(str(tmp_path / 'logos.json'))
    try:
        assert team_logos.safe_remember([{'teams': 'bad'}], league_ids=[39]) == 0
    finally:
        team_logos.set_path(None)


def test_sparks(tmp_path):
    line_watch.set_path(str(tmp_path / 'line.json'))
    try:
        t0 = 1_800_000_000
        state = {
            '1': {'ts': t0 + 9000, 'points': [[t0, 2.0, 3.4, 3.8, 1.9, 1.95], [t0 + 3600, 1.9, 3.5, 4.0, None, 1.95]]},
            '2': {'ts': t0 + 9000, 'points': [[t0, 2.0, 3.4, 3.8, 1.9, 1.95]]},
        }
        with open(tmp_path / 'line.json', 'w') as f:
            json.dump(state, f)
        sp = line_watch.sparks()
        assert list(sp) == ['1']
        assert sp['1']['П1'] == [2.0, 1.9]
        assert 'ТБ 2.5' not in sp['1']          # одна точка — графика нет
        assert sp['1']['first_at'] and sp['1']['last_at']
    finally:
        line_watch.set_path(None)
