# -*- coding: utf-8 -*-
"""Лайв-карточки: статус ставки по счёту, статистика/события, мои ставки, линия Pinnacle, сигнал 85'. Без сети."""
import pytest

from botcore import late85, line_watch, live_extras as lx, my_bets


@pytest.fixture(autouse=True)
def tmp_files(tmp_path):
    my_bets.set_db_path(str(tmp_path / 'my.db'))
    line_watch.set_path(str(tmp_path / 'line.json'))
    late85.set_path(str(tmp_path / 'l85.json'))
    lx._details_cache.clear()
    yield
    line_watch.set_path(None)


def st(sel, h, a, final=False):
    return lx.bet_status(sel, h, a, final)


def test_bet_status():
    assert st('ТБ 2.5', 1, 0) == {'state': 'failing', 'text': 'Нужно ещё 2 гола'}
    assert st('ТБ 2.5', 2, 1)['state'] == 'won'
    assert st('ТМ 2.5', 0, 0)['text'] == 'Пока проходит: можно пропустить ещё 2 гола'
    assert st('ТМ 2.5', 1, 1)['text'] == 'Пока проходит: следующий гол — проигрыш'
    assert st('ТМ 2.5', 2, 1)['state'] == 'lost'
    assert st('ТМ 2.5', 1, 0, final=True)['state'] == 'won'
    assert st('ОБЗ нет', 0, 0)['state'] == 'passing'
    assert st('ОБЗ нет', 1, 1)['state'] == 'lost'
    assert st('ОБЗ', 1, 0)['text'] == 'Нужен гол гостям'
    assert st('П1', 0, 0)['state'] == 'failing' and st('П1', 1, 0)['state'] == 'passing'
    assert st('П1', 1, 0, final=True) == {'state': 'won', 'text': 'Зашла'}
    assert st('X2', 1, 1)['state'] == 'passing' and st('X2', 2, 1)['state'] == 'failing'
    assert st('Ф1 -1.5', 1, 0) is None and st(None, 0, 0) is None


FIX = {'teams': {'home': {'id': 1}, 'away': {'id': 2}},
       'statistics': [
           {'team': {'id': 1}, 'statistics': [{'type': 'Total Shots', 'value': 7}, {'type': 'Shots on Goal', 'value': 3},
                                               {'type': 'Ball Possession', 'value': '61%'}, {'type': 'Red Cards', 'value': None},
                                               {'type': 'expected_goals', 'value': '1.24'}]},
           {'team': {'id': 2}, 'statistics': [{'type': 'Total Shots', 'value': 2}, {'type': 'Ball Possession', 'value': '39%'},
                                               {'type': 'Red Cards', 'value': 1}]}],
       'events': [
           {'time': {'elapsed': 12}, 'team': {'id': 1}, 'player': {'name': 'Ben Yedder'}, 'type': 'Goal', 'detail': 'Normal Goal'},
           {'time': {'elapsed': 30}, 'team': {'id': 2}, 'player': {'name': 'X'}, 'type': 'Card', 'detail': 'Yellow Card'},
           {'time': {'elapsed': 45, 'extra': 2}, 'team': {'id': 2}, 'player': {'name': 'Y'}, 'type': 'Card', 'detail': 'Red Card'},
           {'time': {'elapsed': 60}, 'team': {'id': 1}, 'player': {'name': 'Z'}, 'type': 'Goal', 'detail': 'Missed Penalty'}]}


def test_parse_details():
    d = lx.parse_details(FIX)
    assert d['stats']['home'] == {'shots': 7, 'on_target': 3, 'possession': 61, 'red': 0, 'xg': 1.24}
    assert d['stats']['away']['red'] == 1 and d['stats']['away']['possession'] == 39
    assert [(e['minute'], e['kind'], e['side']) for e in d['events']] == \
        [('12', 'goal', 'home'), ('45+2', 'red', 'away'), ('60', 'missed_penalty', 'home')]


def test_enrich_live():
    my_bets.add_bet({'fixture_id': 7, 'home': 'A', 'away': 'B', 'selection': 'ТБ 2.5', 'odds': 1.9, 'stake': 10})
    t0 = 1_999_900_000
    fx = [{'fixture_id': 7, 'ts': 2_000_000_000, 'home': 'A', 'away': 'B', 'league': 'L', 'league_id': 1}]
    for i, h in enumerate((2.5, 2.4, 2.2)):
        line_watch.line_watch_job(fx, lambda l, d, h=h: {7: {'all_bookmakers': {'Pinnacle': {'home': h, 'draw': 3.5, 'away': 3.0}}}},
                                  lambda t: None, now=t0 + i * 600)
    late85._save({'7': {'signal': True, 'at85': {'over': 2.6, 'line': 1.5, 'score': [1, 1], 'min': 85},
                        'fav': 'home', 'fav_state': 'level'}})
    calls = []

    def req(ep, params):
        calls.append(params)
        return {'response': [FIX]}
    items = [{'fixture_id': 7, 'is_live': True, 'score': '1:1', 'best_bet': {'label': 'П1'}, 'sparkline': []},
             {'fixture_id': 8, 'is_live': False, 'score': None, 'best_bet': {'label': '—'}, 'sparkline': []}]
    lx.enrich_live(items, request=req)
    a, b = items
    assert a['bet_status']['state'] == 'failing'
    assert a['my_bets'][0]['selection'] == 'ТБ 2.5' and a['my_bets'][0]['status']['text'] == 'Нужно ещё 1 гол'
    assert a['late85']['value'] and a['late85']['fav_state'] == 'level'
    assert a['sparkline_source'] == 'pinnacle' and [p['odds'] for p in a['sparkline']] == [2.5, 2.4, 2.2]
    assert a['sparkline_change'] == -12.0 and a['sparkline_label'] == 'П1 Pinnacle'
    assert a['stats']['home']['shots'] == 7 and len(a['events']) == 3
    assert 'bet_status' not in b and b['my_bets'] == [] and 'stats' not in b
    lx.enrich_live(items, request=req)
    assert len(calls) == 1                     # статистика кэшируется
