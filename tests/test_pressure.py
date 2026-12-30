# -*- coding: utf-8 -*-
"""«Кто давит»: накопление снимков статистики и сумма за последние 10 минут. Без сети."""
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


def test_last_ten_minutes():
    feed((5, (2, 1, 0), (0, 0, 0)), (10, (2, 1, 0), (0, None, 0)), (15, (5, 2, 1), (1, 0, 0)), (20, (6, 2, 2), (1, 0, 0)))
    assert pr.recent(7) == {'side': 'home', 'share': 0.88, 'shots': [4, 1], 'on_target': [1, 0], 'corners': [2, 0]}
    feed((25, (6, 2, 2), (4, 2, 1)), (30, (6, 2, 2), (6, 2, 1)))
    assert pr.recent(7)['side'] == 'away' and pr.recent(7)['share'] == 0


def test_even_and_quiet():
    feed((5, (0,) * 3, (0,) * 3), (10, (2, 1, 0), (2, 0, 0)))
    assert pr.recent(7)['side'] == 'even'
    feed((15, (2, 1, 0), (2, 0, 0)), (20, (3, 1, 0), (2, 0, 0)))
    assert pr.recent(7)['side'] == 'quiet'


def test_added_time_and_break():
    feed((36, (0,) * 3, (0,) * 3), (41, (0,) * 3, (0,) * 3), (45, (1, 0, 0), (0,) * 3), (45, (3, 1, 0), (0,) * 3),
         (45, (3, 1, 0), (0,) * 3, 'HT'), (46, (3, 1, 0), (0,) * 3, '2H'))
    assert pr.recent(7)['shots'] == [3, 0]             # добавленное время в счёт, перерыв минут не добавляет


def test_correction_is_not_counted_twice_and_late_answer_ignored():
    feed((5, (3, 0, 0), (0,) * 3), (10, (2, 0, 0), (0,) * 3), (15, (3, 0, 0), (0,) * 3), (14, (9, 0, 0), (0,) * 3))
    assert pr.recent(7)['shots'] == [0, 0]


def test_no_block_without_full_ten_minutes():
    assert pr.recent(7) is None
    assert not pr.observe(fx(10, (1, 1, 1), (0, 0, 0), stats=False))
    assert not pr.observe(fx(90, (1, 1, 1), (0, 0, 0), short='FT'))
    feed((8, (1, 0, 0), (0,) * 3))
    assert pr.recent(7) is None
    feed((30, (9, 0, 0), (0,) * 3), (35, (9, 0, 0), (0,) * 3))
    assert pr.recent(7) is None                        # после перерыва в данных сумма за 22 минуты сюда не попадает
    feed((40, (9, 0, 0), (0,) * 3))
    assert pr.recent(7)['side'] == 'quiet'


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
    assert pr._load()['3']['pts'] == [[6, 2, 1, 0, 0, 0, 0]] and '500' not in pr._load()
    assert pr.pressure_job(lambda *a: None, 0) == 0    # API молчит — не падаем


def test_live_card_gets_pressure():
    lx.prime_details([fx(5, (2, 1, 1), (0, 0, 0))])
    item = {'fixture_id': 7, 'is_live': True, 'score': '0:0'}
    lx.enrich_live([item], request=lambda *a: {'response': [fx(10, (2, 1, 1), (1, 0, 0))]}, fetch_details=False)
    assert 'pressure' not in item
    lx._details_cache.clear()
    lx.enrich_live([item], request=lambda *a: {'response': [fx(10, (2, 1, 1), (1, 0, 0))]})
    assert item['pressure']['shots'] == [2, 1]
