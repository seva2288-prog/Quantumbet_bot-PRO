# -*- coding: utf-8 -*-
"""Дневной лимит «Моих ставок». Без сети."""
from datetime import datetime, timezone

import pytest

from botcore import app_tools, bet_limits, my_bets

NOW = datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc)          # 18:00 МСК
YESTERDAY = datetime(2026, 12, 31, 20, 59, tzinfo=timezone.utc)  # 23:59 МСК 31.12
AFTER_MIDNIGHT = datetime(2026, 12, 31, 21, 1, tzinfo=timezone.utc)  # 00:01 МСК 01.01


@pytest.fixture(autouse=True)
def tmp_files(tmp_path, monkeypatch):
    monkeypatch.setitem(app_tools._paths, 'bet_limits.json', str(tmp_path / 'lim.json'))
    my_bets.set_db_path(str(tmp_path / 'my.db'))


def bet(stake, at=NOW, result=None, **kw):
    b = my_bets.add_bet({'home': 'A', 'away': 'B', 'selection': 'П1', 'odds': 2, 'stake': stake, **kw}, now=at)
    return my_bets.set_result(b['id'], result, now=NOW) if result else b


def test_no_limits_by_default():
    s = bet_limits.status(NOW)
    assert s['limits'] == {'stake': None, 'loss': None} and s['left'] == {'stake': None, 'loss': None}


def test_save_parses_and_switches_off():
    assert bet_limits.save_limits({'stake': '1 000,5', 'loss': 300}) == {'stake': 1000.5, 'loss': 300}
    assert bet_limits.save_limits({'loss': ''}) == {'stake': 1000.5, 'loss': None}
    assert bet_limits.save_limits({'stake': 0})['stake'] is None
    for bad in ('abc', -5, 'nan', 'inf'):
        with pytest.raises(ValueError):
            bet_limits.save_limits({'stake': bad})


def test_stakes_counted_by_msk_day_without_refunds():
    bet_limits.save_limits({'stake': 100})
    bet(500, at=YESTERDAY)
    bet(30, at=AFTER_MIDNIGHT)
    bet(20)
    bet(40, result='void')
    s = bet_limits.status(NOW)
    assert s['day'] == '2027-01-01' and s['staked'] == 50 and s['left']['stake'] == 50
    bet(70)
    assert bet_limits.status(NOW)['left']['stake'] == 0


def test_loss_is_net_and_by_match_day():
    bet_limits.save_limits({'loss': 100})
    bet(80, result='loss')
    bet(30, result='win')
    bet(25)                                                      # в игре
    # вчерашний матч рассчитан сегодня: в сегодняшний проигрыш не входит
    bet(500, at=YESTERDAY, match_time='31.12.2026 22:00', result='loss')
    # поставлено вчера на сегодняшний матч: входит
    bet(10, at=YESTERDAY, match_time='01.01.2027 16:00', result='loss')
    # матч завтра: не в сегодняшнем риске
    bet(60, match_time='02.01.2027 16:00')
    s = bet_limits.status(NOW)
    assert (s['loss'], s['pending'], s['left']['loss']) == (60, 25, 40)
    bet(200, result='win')
    assert bet_limits.status(NOW)['loss'] == 0


def test_route():
    from botcore import common, routes_app

    def call(**kw):
        # без test_client: первый запрос запретил бы другим тестам импортировать маршруты
        with common.app.test_request_context('/api/my_bets/limits', **kw):
            return common.app.make_response(routes_app.api_my_bets_limits())
    r = call(method='POST', json={'stake': '50', 'loss': ''})
    assert r.status_code == 200 and r.get_json()['left'] == {'stake': 50, 'loss': None}
    assert call(method='POST', json={'stake': 'x'}).status_code == 400
    assert call().get_json()['limits']['stake'] == 50
