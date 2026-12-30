# -*- coding: utf-8 -*-
"""Волна давления: накопление снимков статистики и разбивка по пятиминуткам. Без сети."""
import pytest

from botcore import live_extras as lx, pressure as pr


@pytest.fixture(autouse=True)
def tmp_files(tmp_path):
    pr.set_path(str(tmp_path / 'pressure.json'))
    lx._details_cache.clear()
    yield
    pr.set_path(None)


def fx(minute, h, a, short='1H', fid=7, stats=True):
    block = lambda tid, v: {'team': {'id': tid}, 'statistics': [
        {'type': k, 'value': x} for k, x in zip(pr.KEYS, v)]}
    return {'fixture': {'id': fid, 'status': {'short': short, 'elapsed': minute}},
            'teams': {'home': {'id': 1}, 'away': {'id': 2}}, 'goals': {}, 'events': [],
            'statistics': [block(2, a), block(1, h)] if stats else []}


def feed(*rows):
    for r in rows:
        pr.observe(fx(*r), 1000)


def test_bars_by_five_minutes():
    feed((5, (2, 1, 1), (0, None, 0)), (10, (2, 1, 1), (3, 1, 2)))
    assert pr.wave(7)['bars'] == [[4, 0], [0, 6]]      # порядок команд в ответе API неважен, null = 0


def test_delta_is_spread_over_minutes():
    feed((4, (0, 0, 0), (0, 0, 0)), (8, (4, 0, 0), (0, 0, 0)))
    assert pr.wave(7)['bars'] == [[1, 0], [3, 0]]


def test_added_time_stays_in_first_half_and_break_adds_nothing():
    feed((40, (0, 0, 0), (0, 0, 0)), (45, (1, 0, 0), (0, 0, 0)), (45, (3, 0, 0), (0, 0, 0)),
         (45, (3, 0, 0), (0, 0, 0), 'HT'), (50, (3, 0, 0), (2, 0, 0), '2H'))
    w = pr.wave(7)
    assert w['bars'][8:] == [[3, 0], [0, 2]]
    assert w['bars'][:8] == [None] * 8                 # матч подхвачен с 40-й: раньше данных нет, а не нули


def test_correction_is_not_counted_twice_and_late_answer_ignored():
    feed((5, (3, 0, 0), (0, 0, 0)), (10, (2, 0, 0), (0, 0, 0)), (12, (3, 0, 0), (0, 0, 0)), (11, (9, 0, 0), (0, 0, 0)))
    assert pr.wave(7)['bars'] == [[3, 0], [0, 0], [0, 0]]


def test_gap_after_restart_is_no_data():
    feed((5, (1, 0, 0), (0, 0, 0)), (8, (1, 0, 0), (0, 0, 0)), (30, (9, 0, 0), (0, 0, 0)), (35, (9, 0, 0), (1, 0, 0)))
    b = pr.wave(7)['bars']
    assert b[0] == [1, 0] and b[2:6] == [None] * 4 and b[6] == [0, 1]


def test_now():
    feed((5, (0, 0, 0), (0, 0, 0)), (10, (0, 0, 0), (0, 0, 0)), (15, (3, 1, 1), (0, 0, 0)), (20, (4, 1, 2), (1, 0, 0)))
    assert pr.wave(7)['now'] == {'side': 'home', 'share': 0.88, 'shots': 4, 'corners': 2}
    feed((25, (4, 1, 2), (3, 1, 0)), (30, (6, 1, 2), (3, 1, 0)))
    assert pr.wave(7)['now'] == {'side': 'even', 'share': 0.4}


def test_nothing_to_draw():
    assert pr.wave(7) is None
    assert not pr.observe(fx(10, (1, 1, 1), (0, 0, 0), stats=False))
    assert not pr.observe(fx(90, (1, 1, 1), (0, 0, 0), short='FT'))
    feed((3, (1, 0, 0), (0, 0, 0)))
    assert pr.wave(7) is None                          # одна пятиминутка — остаётся обычный таймлайн


def test_job_batches_saves_and_prunes():
    calls = []

    def request(ep, params):
        calls.append(params)
        if 'live' in params:
            return {'response': [fx(6, (0,) * 3, (0,) * 3, fid=i) for i in range(1, 26)] + [fx(1, (0,) * 3, (0,) * 3, 'NS', 99)]}
        return {'response': [fx(6, (2, 1, 0), (0, 0, 0), fid=int(i)) for i in params['ids'].split('-')]}
    pr.observe(fx(80, (1, 1, 1), (0, 0, 0), '2H', 500), 1000)
    assert pr.pressure_job(request, now_ts=1000 + pr.KEEP_SECONDS + 1) == 25
    assert len(calls) == 3 and '99' not in calls[2]['ids'].split('-')
    pr.set_path(pr._path)                              # перезапуск: читаем с диска
    assert pr.wave(3)['bars'][0][0] == 2.5 and '500' not in pr._load()
    assert pr.pressure_job(lambda *a: None, 0) == 0    # API молчит — не падаем


def test_live_card_gets_wave():
    lx.prime_details([fx(5, (2, 1, 1), (0, 0, 0))])
    item = {'fixture_id': 7, 'is_live': True, 'score': '0:0'}
    lx.enrich_live([item], request=lambda *a: {'response': [fx(10, (2, 1, 1), (1, 0, 0))]}, fetch_details=False)
    assert 'pressure' not in item
    lx._details_cache.clear()
    lx.enrich_live([item], request=lambda *a: {'response': [fx(10, (2, 1, 1), (1, 0, 0))]})
    assert item['pressure']['bars'] == [[4, 0], [0, 1]]
