# -*- coding: utf-8 -*-
"""Бумажные стратегии: правила, запись в CLV-трекер, отдельный блок в отчёте. Без сети."""
from datetime import datetime, timezone

from botcore import paper, clv_tracker, app_tools


def books(home, draw, away, soft_draw=None):
    return {'all_bookmakers': {
        'Pinnacle': {'home': home, 'draw': draw, 'away': away},
        'Bet365': {'home': home * 0.97, 'draw': soft_draw or draw * 0.97, 'away': away * 0.97},
    }}


def fixture(fid, league_id, kickoff='2030-01-05T18:00:00+00:00'):
    return {'fixture': {'id': fid, 'date': kickoff, 'status': {'short': 'NS'}},
            'league': {'id': league_id, 'name': 'L%d' % league_id},
            'teams': {'home': {'name': 'H%d' % fid}, 'away': {'name': 'A%d' % fid}}}


def test_nl_draw_rule_band():
    hit = paper.evaluate(88, books(1.30, 5.5, 10.0, soft_draw=5.8))     # ничья ~18%
    assert [(s, sel) for s, sel, *_ in hit] == [('paper_nl_draw', 'X')]
    assert hit[0][3] == 5.8 and hit[0][4] == 'Bet365'                   # лучший кэф
    assert paper.evaluate(88, books(2.3, 3.3, 3.2)) == []               # ничья ~30% — мимо
    assert paper.evaluate(39, books(1.30, 5.5, 10.0)) == []             # другая лига


def test_pt_home_rule():
    assert [s for s, *_ in paper.evaluate(94, books(1.18, 7.5, 15.0))] == ['paper_pt_home']
    assert paper.evaluate(94, books(1.60, 4.0, 5.8)) == []


def test_record_and_report_separate(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    matches = [fixture(1, 88), fixture(2, 94), fixture(3, 39)]
    odds = {1: books(1.30, 5.5, 10.0), 2: books(1.18, 7.5, 15.0), 3: books(1.30, 5.5, 10.0)}
    n = paper.record_paper_picks(matches, get_odds=lambda fid: odds[fid],
                                 parse_time=lambda s: '05.01.2030 21:00')
    assert n == 2
    assert paper.record_paper_picks(matches, get_odds=lambda fid: odds[fid],
                                    parse_time=lambda s: '05.01.2030 21:00') == 0   # без дублей
    with clv_tracker._conn() as c:
        rows = {r['source']: r['selection'] for r in c.execute('SELECT * FROM clv_picks')}
    assert rows == {'paper_nl_draw': 'X', 'paper_pt_home': 'П1'}
    assert clv_tracker.clv_by_fixture([1, 2]) == {}                     # на карточках бумаги нет
    rep = clv_tracker.build_report(7, now=datetime(2030, 1, 6, tzinfo=timezone.utc))
    assert 'Бумажные стратегии' in rep and 'ничья Эредивизи' in rep
    assert 'Ставок с начавшимися матчами за период нет' in rep          # в итоги не попали
    wk = app_tools.clv_weekly()                                         # создано сейчас
    assert wk['total']['n'] == 0
