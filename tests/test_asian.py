# -*- coding: utf-8 -*-
"""Бумага «азиатские линии»: разбор всех линий, расчёт четвертных ставок, отбор, CLV и результат. Без сети."""
from datetime import datetime, timezone

from botcore import asian, clv_tracker, app_extra
from botcore.football_api import FootballAPI


def bm(name, ah=None, ou=None, mw=None):
    bets = []
    if mw:
        bets.append({'id': 1, 'name': 'Match Winner', 'values': [
            {'value': 'Home', 'odd': str(mw[0])}, {'value': 'Draw', 'odd': str(mw[1])}, {'value': 'Away', 'odd': str(mw[2])}]})
    if ah:
        bets.append({'id': 4, 'name': 'Asian Handicap', 'values': [
            v for line, (h, a) in ah.items() for v in ({'value': f'Home {line}', 'odd': str(h)},
                                                       {'value': f'Away {line}', 'odd': str(a)})]})
    if ou:
        bets.append({'id': 5, 'name': 'Goals Over/Under', 'values': [
            v for line, (o, u) in ou.items() for v in ({'value': f'Over {line}', 'odd': str(o)},
                                                       {'value': f'Under {line}', 'odd': str(u)})]})
    return {'name': name, 'bets': bets}


def extract(books):
    return FootballAPI.__new__(FootballAPI)._extract_best_odds(books)


def sample():
    return extract([
        bm('Pinnacle', ah={'-0.25': (1.95, 1.95), '-0.5': (2.30, 1.66), '+0': (1.62, 2.38)},
           ou={'2.5': (2.0, 1.9), '2.75': (2.20, 1.72)}),
        bm('Bet365', ah={'-0.25': (2.08, 1.80), '-0.5': (2.25, 1.62)}, ou={'2.75': (2.15, 1.70)},
           mw=(2.3, 3.3, 3.2)),
        bm('Marathonbet', ah={'-0.25': (1.90, 1.88)}, ou={'2.75': (2.10, 1.86)}, mw=(2.2, 3.3, 3.3)),
        bm('1xBet', ou={'2.75': (2.12, 1.70)}, mw=(2.25, 3.3, 3.3)),
    ])


def test_extract_all_lines_and_keep_old_keys():
    o = sample()
    assert o['asian']['Pinnacle']['ah']['-0.25'] == {'H': 1.95, 'A': 1.95}
    assert o['asian']['Pinnacle']['ah']['0'] == {'H': 1.62, 'A': 2.38}        # '+0' -> '0'
    assert o['asian']['Pinnacle']['ou']['2.75'] == {'O': 2.20, 'U': 1.72}
    assert o['all_bookmakers']['Bet365']['ah_h_m05'] == 2.25                  # старые ключи на месте
    assert o['all_bookmakers']['Pinnacle']['over25'] == 2.0


def test_labels_and_parse():
    assert asian.label('ah', '-0.25', 'H') == 'Ф1 -0.25'
    assert asian.label('ah', '-0.25', 'A') == 'Ф2 +0.25'
    assert asian.label('ah', '0', 'A') == 'Ф2 +0'
    assert asian.label('ou', '2.75', 'U') == 'ТМ 2.75'
    assert asian.parse('Ф2 +0.25') == ('ah', 'A', 0.25)
    assert asian.parse('ТБ 2.25') == ('ou', 'O', 2.25)
    assert asian.parse('П1') is None
    assert asian._pair_key('ah', 'A', 0.25) == '-0.25'


def test_quarter_and_whole_settlement():
    # Ф1 −0.25 при ничьей: половина возврат, половина проигрыш
    assert asian.outcome('Ф1 -0.25', 1, 1, 2.0) == ('loss', -0.5)
    assert asian.outcome('Ф1 -0.25', 2, 1, 2.0) == ('win', 1.0)
    # Ф1 −0.75 при победе в 1 мяч: половина выигрыш, половина возврат
    assert asian.outcome('Ф1 -0.75', 1, 0, 2.0) == ('win', 0.5)
    assert asian.outcome('Ф2 +0', 1, 1, 1.9) == ('push', 0.0)
    assert asian.outcome('ТБ 2.25', 1, 1, 2.0) == ('loss', -0.5)
    assert asian.outcome('ТМ 2.75', 2, 1, 2.0) == ('loss', -0.5)
    assert asian.outcome('ТБ 3', 2, 1, 2.0) == ('push', 0.0)
    assert asian.outcome('ТМ 2', 1, 0, 1.8) == ('win', 0.8)


def test_best_picks_rule():
    picks = asian.best_picks(sample(), min_edge=2, max_edge=15)
    # Ф1 −0.25: Pinnacle 50%, Bet365 2.08 -> +4%; ТБ 2.75: честная ~43.9%, лучший 2.15 -> ~ −5.6% (нет)
    assert picks['ah']['label'] == 'Ф1 -0.25' and picks['ah']['bookmaker'] == 'Bet365'
    assert abs(picks['ah']['edge'] - 0.04) < 1e-6
    # ТМ 2.75: честная ~56%, Marathonbet 1.86 -> ~ +4%
    assert picks['ou']['label'] == 'ТМ 2.75' and picks['ou']['bookmaker'] == 'Marathonbet'
    assert all(r['label'] not in ('ТБ 2.5', 'ТМ 2.5') for r in asian.evaluate(sample()))   # 2.5 пропускаем


def test_only_lines_near_main():
    o = extract([bm('Pinnacle', ah={'-0.25': (1.95, 1.95), '-1.5': (4.0, 1.25)}),
                 bm('Bet365', ah={'-0.25': (1.90, 1.90), '-1.5': (4.9, 1.15)})])
    assert asian.main_line(o, 'ah') == -0.25
    assert asian.best_picks(o, min_edge=2, max_edge=15) == {}            # Ф1 −1.5 далеко от основной
    assert [r['label'] for r in asian.evaluate(o, line_range=2) if r['edge'] > 0.02] == ['Ф1 -1.5']


def fixture(fid, league_id=39):
    return {'fixture': {'id': fid, 'date': '2030-01-05T18:00:00+00:00', 'status': {'short': 'NS'}},
            'league': {'id': league_id, 'name': 'Premier League'},
            'teams': {'home': {'name': 'H'}, 'away': {'name': 'A'}}}


def test_record_close_settle_report(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    pt = lambda s: '05.01.2030 21:00'
    n = asian.record_picks([fixture(7), fixture(8, league_id=999)], get_odds=lambda fid: sample(), parse_time=pt)
    assert n == 2                                                           # лига 999 не рыночная
    assert asian.record_picks([fixture(7)], get_odds=lambda fid: sample(), parse_time=pt) == 0
    with clv_tracker._conn() as c:
        rows = {r['source']: dict(r) for r in c.execute('SELECT * FROM clv_picks')}
    assert rows['paper_asian_ah']['selection'] == 'Ф1 -0.25'
    assert rows['paper_asian_tot']['selection'] == 'ТМ 2.75'
    # закрытие: Pinnacle сдвинулся к хозяевам
    close = extract([bm('Pinnacle', ah={'-0.25': (1.80, 2.10)}, ou={'2.75': (2.30, 1.65)})])
    kick = datetime(2030, 1, 5, 18, 0, tzinfo=timezone.utc)
    assert clv_tracker.capture_closing(now=datetime(2030, 1, 5, 17, 0, tzinfo=timezone.utc),
                                       fetch=lambda fid: close) == 2
    clv_tracker.capture_closing(now=kick, fetch=lambda fid: close)
    with clv_tracker._conn() as c:
        r = dict(c.execute("SELECT * FROM clv_picks WHERE source='paper_asian_ah'").fetchone())
    assert r['close_odds'] == 1.80 and r['clv'] > 0
    res = {'status': 'FT', 'is_final': True, 'goals': {'home': 1, 'away': 1}}
    assert clv_tracker.settle_results(now=datetime(2030, 1, 6, tzinfo=timezone.utc), get_result=lambda fid: res) == 2
    with clv_tracker._conn() as c:
        got = {r['source']: (r['result'], r['profit']) for r in c.execute('SELECT * FROM clv_picks')}
    assert got['paper_asian_ah'] == ('loss', -0.5)                         # 1:1 на Ф1 −0.25
    assert got['paper_asian_tot'][0] == 'win'                              # 2 мяча < 2.75
    rep = clv_tracker.build_report(7, now=datetime(2030, 1, 6, tzinfo=timezone.utc))
    assert 'азиатская фора' in rep and 'азиатские тоталы' in rep
    assert clv_tracker.clv_by_fixture([7]) == {}                           # на карточках бумаги нет
    names = [s['source'] for s in app_extra.paper_summary()['strategies']]
    assert 'paper_asian_ah' in names and 'paper_asian_tot' in names


def test_stale_athletic_betis_pick_removed(tmp_path):
    db = str(tmp_path / 'clv.db')
    clv_tracker.set_db_path(db)
    with clv_tracker._conn() as c:
        for fid, sel, odds in ((1570494, 'ТБ 2.75', 1.88), (1557528, 'ТМ 3', 1.94)):
            c.execute("INSERT INTO clv_picks (created_at, source, fixture_id, selection, odds_taken)"
                      " VALUES ('2026-12-21 18:00:37', 'paper_asian_tot', ?, ?, ?)", (fid, sel, odds))
    clv_tracker.set_db_path(db)                                         # при старте бота
    with clv_tracker._conn() as c:
        assert [r[0] for r in c.execute('SELECT fixture_id FROM clv_picks')] == [1557528]
