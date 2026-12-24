# -*- coding: utf-8 -*-
"""Линия Pinnacle, азиатская фора ±0.5, лучший кэф, «Мои ставки», бумажные стратегии, «кто не вышел». Без сети."""
from datetime import datetime, timezone

import pytest

from botcore import app_extra, clv_tracker, line_watch, lineups, my_bets
from botcore.football_api import FootballAPI


@pytest.fixture(autouse=True)
def tmp_files(tmp_path):
    line_watch.set_path(str(tmp_path / 'line.json'))
    my_bets.set_db_path(str(tmp_path / 'my.db'))
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    lineups.set_path(str(tmp_path / 'lineups.json'))
    lineups._REPORT_CACHE.clear()
    yield
    line_watch.set_path(None)


# ------------------------------------------------------------
# азиатская фора в разборе линии
# ------------------------------------------------------------
def test_asian_handicap_half_lines_parsed():
    api = FootballAPI.__new__(FootballAPI)

    def bet(bid, name, values):
        return {'id': bid, 'name': name, 'values': [{'value': v, 'odd': str(o)} for v, o in values]}
    odds = api._extract_best_odds([
        {'bookmaker': {'name': 'Bet365'}, 'bets': [
            bet(1, 'Match Winner', [('Home', 2.0), ('Draw', 3.5), ('Away', 4.0)]),
            bet(4, 'Asian Handicap', [('Home -0.5', 2.05), ('Away +0.5', 1.85), ('Home -1', 2.6),
                                      ('Home +0.5', 1.36), ('Away -0.5', 4.1)]),
            bet(19, 'Asian Handicap First Half', [('Home -0.5', 9.0)]),
        ]},
        {'bookmaker': {'name': 'OnlyAH'}, 'bets': [bet(4, 'Asian Handicap', [('Home -0.5', 2.5)])]},
    ])
    b = odds['all_bookmakers']['Bet365']
    assert (b['ah_h_m05'], b['ah_a_p05'], b['ah_h_p05'], b['ah_a_m05']) == (2.05, 1.85, 1.36, 4.1)
    assert b['home'] == 2.0 and odds['home_odds'] == 2.0          # фора не смешивается с П1
    assert 'OnlyAH' not in odds['all_bookmakers']


# ------------------------------------------------------------
# лучший кэф с равными рынками
# ------------------------------------------------------------
def test_best_odds_equivalents():
    data = {'all_bookmakers': {
        'Pinnacle': {'home': 2.0, 'draw': 3.6, 'away': 4.0, 'ah_h_m05': 2.0},
        'Bet365': {'home': 1.95, 'draw': 3.5, 'away': 3.9, 'ah_h_m05': 2.12},
        'Marathonbet': {'home': 2.05, 'draw': 3.4, 'away': 3.8},
    }}
    res = {s['selection']: s for s in app_extra.best_odds(data)['selections']}
    p1 = res['П1']
    assert p1['best']['bm'] == 'Bet365' and p1['best']['equivalent'] and p1['best']['odds'] == 2.12
    assert p1['equivalent_better'] == pytest.approx(3.4, abs=0.1)
    assert p1['source'] == 'Pinnacle' and p1['edge'] > 0


def test_best_odds_skips_stale_top():
    data = {'all_bookmakers': {f'B{i}': {'home': 2.0} for i in range(4)}}
    data['all_bookmakers']['Old'] = {'home': 3.0}
    p1 = app_extra.best_odds(data)['selections'][0]
    assert p1['rows'][0]['bm'] == 'Old' and p1['rows'][0]['stale']
    assert p1['best']['odds'] == 2.0


def test_best_odds_rows_limit():
    data = {'all_bookmakers': {f'B{i}': {'home': 2.0 + i / 100} for i in range(10)}}
    assert len(app_extra.best_odds(data)['selections'][0]['rows']) == app_extra.ROWS_PER_SELECTION
    assert len(app_extra.best_odds(data, rows=25)['selections'][0]['rows']) == 10


# ------------------------------------------------------------
# линия Pinnacle и пуш
# ------------------------------------------------------------
FIX = [{'fixture_id': 7, 'ts': 2_000_000_000, 'home': 'Hearts', 'away': 'Pafos', 'league': 'UECL', 'league_id': 848}]


def league_odds(home, soft=None):
    """Pinnacle + Bet365; soft — кэф Bet365 на П1 (по умолчанию чуть ниже честного)."""
    return lambda lid, d: {7: {'all_bookmakers': {
        'Pinnacle': {'home': home, 'draw': 3.5, 'away': 3.0, 'over25': 1.9, 'under25': 1.95},
        'Bet365': {'home': soft or round(home - 0.05, 2), 'draw': 3.4, 'away': 2.9}}}}


def test_line_watch_points_and_value_push():
    sent = []
    t0 = 1_999_900_000
    assert line_watch.line_watch_job(FIX, league_odds(2.50), sent.append, now=t0) == 1
    assert line_watch.line_watch_job(FIX, league_odds(2.50), sent.append, now=t0 + 600) == 0   # без изменений
    line_watch.line_watch_job(FIX, league_odds(2.30), sent.append, now=t0 + 1200)               # −8%
    assert not sent
    # −12%, но Bet365 уже подтянулся (ниже честной) -> в списке, без пуша
    line_watch.line_watch_job(FIX, league_odds(2.20), sent.append, now=t0 + 1800)
    assert not sent
    al = line_watch.recent_alerts(days=2, now=t0 + 1800)
    assert al[0]['drop'] == 12.0 and not al[0]['pushed'] and al[0]['offer'] is None
    # Pinnacle 2.15, Bet365 ещё 2.45 -> перевес, пуш с конторой, кэфом и честной ценой
    line_watch.line_watch_job(FIX, league_odds(2.15, soft=2.45), sent.append, now=t0 + 2400)
    assert len(sent) == 1
    assert 'П1: Pinnacle 2.50 → 2.15 (−14.0%)' in sent[0] and 'Bet365 даёт 2.45' in sent[0] and 'перевес +' in sent[0]
    line_watch.line_watch_job(FIX, league_odds(2.00, soft=2.40), sent.append, now=t0 + 3000)
    assert len(sent) == 1                                                                       # один пуш на исход
    h = line_watch.history(7)
    assert h['available'] and h['series']['П1']['values'] == [2.5, 2.3, 2.2, 2.15, 2.0]
    al = line_watch.recent_alerts(days=2, now=t0 + 3000)
    assert al[0]['pushed'] and al[0]['offer']['book'] == 'Bet365' and al[0]['at_ts'] == t0 + 1800


def test_value_offer_gent_brann():
    """Gent–Brann: П2 Pinnacle упал до 3.33, Фонбет 3.35 — перевеса нет, пуш не нужен."""
    data = {'all_bookmakers': {'Pinnacle': {'home': 2.12, 'draw': 3.75, 'away': 3.33},
                               'Fonbet': {'home': 2.10, 'draw': 3.70, 'away': 3.35}}}
    assert line_watch.value_offer(data, 'away') is None
    data['all_bookmakers']['Fonbet']['away'] = 3.70
    o = line_watch.value_offer(data, 'away')
    assert o['book'] == 'Fonbet' and o['edge'] >= 2 and 3.4 < o['fair_odds'] < 3.6


def test_line_watch_skips_started_and_no_pinnacle():
    assert line_watch.line_watch_job(FIX, league_odds(2.5), lambda t: None, now=2_000_000_100) == 0
    nop = lambda lid, d: {7: {'all_bookmakers': {'Bet365': {'home': 2.0}}}}
    assert line_watch.line_watch_job(FIX, nop, lambda t: None, now=1_999_900_000) == 0
    assert not line_watch.history(7)['available']


# ------------------------------------------------------------
# мои ставки
# ------------------------------------------------------------
NOW = datetime(2030, 1, 5, 17, 0, tzinfo=timezone.utc)
KICK = int(datetime(2030, 1, 5, 18, 0, tzinfo=timezone.utc).timestamp())
ODDS = {'all_bookmakers': {'Pinnacle': {'home': 2.0, 'draw': 3.6, 'away': 4.0}}}


def test_my_bets_flow():
    with pytest.raises(ValueError):
        my_bets.add_bet({'selection': 'П1', 'odds': '0.9', 'stake': 10, 'home': 'A'})
    with pytest.raises(ValueError):
        my_bets.add_bet({'selection': 'П1', 'odds': 2, 'stake': 10})            # нет матча
    b1 = my_bets.add_bet({'fixture_id': 7, 'home': 'A', 'away': 'B', 'kickoff_ts': KICK,
                          'selection': 'П1', 'odds': '2,20', 'stake': 10}, now=NOW)
    b2 = my_bets.add_bet({'home': 'C', 'away': 'D', 'selection': 'Ф1 -1.5', 'odds': 3, 'stake': 5}, now=NOW)
    assert b1['odds'] == 2.2
    assert my_bets.capture_closing(now=NOW, fetch=lambda fid: ODDS) == 1
    b1 = my_bets.get_bet(b1['id'])
    assert b1['clv'] is not None and b1['clv'] > 0
    res = {'status': 'FT', 'is_final': True, 'goals': {'home': 2, 'away': 1}}
    late = datetime(2030, 1, 5, 21, 0, tzinfo=timezone.utc)
    assert my_bets.settle(now=late, get_result=lambda fid: res) == 1
    assert my_bets.get_bet(b1['id'])['result'] == 'win'
    my_bets.set_result(b2['id'], 'loss')
    s = my_bets.summary()
    assert s['settled'] == 2 and s['profit'] == pytest.approx(12 - 5)
    assert s['roi'] == pytest.approx(7 / 15 * 100, abs=0.1)
    assert s['n_clv'] == 1
    assert my_bets.delete_bet(b2['id']) and my_bets.summary()['n'] == 1


def test_my_bets_from_bot_card():
    """Кнопка «Поставил» в карточке: исход из типа ставки бота, начало из match_time МСК."""
    b = my_bets.add_bet({'fixture_id': 9, 'home': 'A', 'away': 'B', 'bet_type': 'under', 'label': 'ТМ 2.5 (рынок)',
                         'match_time': '05.01.2030 21:00', 'odds': 1.9, 'stake': 5})
    assert b['selection'] == 'ТМ 2.5' and b['kickoff_utc'] == '2030-01-05 18:00:00'


# ------------------------------------------------------------
# бумажные стратегии
# ------------------------------------------------------------
def test_paper_summary_progress_and_verdict():
    for i in range(3):
        clv_tracker.record_pick({'fixture_id': 100 + i, 'home': 'A', 'away': 'B', 'match_time': '05.01.2030 21:00'},
                                source='paper_nl_draw', best_bet={'type': 'draw', 'label': 'X', 'odds': 4.0})
    with clv_tracker._conn() as c:
        c.execute("UPDATE clv_picks SET clv = 3.0, close_final = 1")
    s = {x['source']: x for x in app_extra.paper_summary()['strategies']}
    nl = s['paper_nl_draw']
    assert nl['n'] == 3 and nl['n_clv'] == 3 and nl['progress'] == 6 and nl['verdict'] == 'wait'
    assert s['paper_lineup']['n'] == 0


# ------------------------------------------------------------
# кто не вышел
# ------------------------------------------------------------
def xi(ids, named=True):
    return [{'player': {'id': i, 'name': f'P{i}' if named else None}} for i in ids]


def test_lineup_report_missing_names():
    core_h, core_a = list(range(100, 111)), list(range(200, 211))
    today_h = core_h[:7] + [150, 151, 152, 153]          # 4 из основы нет
    past = {f: {'response': [{'team': {'id': 1}, 'startXI': xi(core_h)},
                             {'team': {'id': 2}, 'startXI': xi(core_a)}]} for f in range(500, 506)}

    def req(endpoint, params):
        if endpoint == '/fixtures' and 'id' in params:
            return {'response': [{'teams': {'home': {'id': 1, 'name': 'Hearts'}, 'away': {'id': 2, 'name': 'Pafos'}}}]}
        if endpoint == '/fixtures' and 'team' in params:
            return {'response': [{'fixture': {'id': f, 'status': {'short': 'FT'}}} for f in range(500, 506)]}
        if endpoint == '/fixtures/lineups':
            if params['fixture'] == 77:
                return {'response': [{'team': {'id': 1}, 'startXI': xi(today_h), 'substitutes': xi(core_h[7:])},
                                     {'team': {'id': 2}, 'startXI': xi(core_a)}]}
            return past[params['fixture']]
        return {}
    rep = lineups.lineup_report(77, request=req)
    assert rep['available'] and rep['r_home'] == 4 and rep['r_away'] == 0
    assert sorted(rep['miss_home']) == ['P107', 'P108', 'P109', 'P110'] and rep['miss_away'] == []

    def no_lineups(endpoint, params):
        if endpoint == '/fixtures':
            return {'response': [{'teams': {'home': {'id': 1}, 'away': {'id': 2}}}]}
        return {'response': []}
    lineups._REPORT_CACHE.clear()
    assert not lineups.lineup_report(78, request=no_lineups)['available']
