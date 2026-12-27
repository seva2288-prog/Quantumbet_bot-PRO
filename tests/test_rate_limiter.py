# -*- coding: utf-8 -*-
"""Лимитер API-Football: при исчерпании лимита ждёт, а не виснет навсегда."""
import threading
import time

import pytest

pytest.importorskip('flask')


def test_full_window_waits_and_continues():
    from botcore.common import APIRateLimiter
    lim = APIRateLimiter(max_requests=3, time_window=0.3)
    done = []

    def work():
        lim.wait_if_needed()
        done.append(time.time())

    start = time.time()
    threads = [threading.Thread(target=work, daemon=True) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(done) == 8                       # раньше: вечная блокировка
    assert sorted(done)[3] - start >= 0.25      # четвёртый дождался окна


def test_admin_proxy_leaves_half_of_limit_to_bot(monkeypatch):
    from botcore import common, routes_data
    monkeypatch.setattr(common, 'ADMIN_TOKEN', 'tok')
    calls = []
    monkeypatch.setattr(routes_data.football_api, '_make_request',
                        lambda *a, **k: calls.append(a) or {'response': []})
    lim = common.APIRateLimiter(max_requests=4, time_window=60)
    monkeypatch.setattr(routes_data.football_api, 'rate_limiter', lim)
    get = lambda: routes_data.app.test_client().get(
        '/api/admin/apifootball?endpoint=/fixtures', headers={'X-Admin-Token': 'tok'})
    lim.wait_if_needed()
    assert get().status_code == 200
    lim.wait_if_needed()
    r = get()
    assert r.status_code == 429 and r.headers['Retry-After'] == '10'
    assert len(calls) == 1
