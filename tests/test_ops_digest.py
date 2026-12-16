# -*- coding: utf-8 -*-
"""Сводка для еженедельного разбора: журнал проблем, здоровье задач, CLV. Без сети."""
import json
import logging
from datetime import datetime, timezone

import pytest

from botcore import clv_tracker as ct
from botcore import ops_digest as od


@pytest.fixture
def env(tmp_path):
    ct.set_db_path(str(tmp_path / 'clv.db'))
    od.set_log_path(str(tmp_path / 'ops.jsonl'))
    h = od.OpsLogHandler(level=logging.INFO)
    lg = logging.getLogger('test_ops_digest')
    lg.setLevel(logging.INFO)
    lg.addHandler(h)
    yield lg
    lg.removeHandler(h)
    ct._db_path = None
    od._path = None


def test_handler_records_problems_and_jobs(env, tmp_path):
    env.info("обычная строка — не пишется")
    env.info("▶️ START: clv_close")
    env.info("✅ END: clv_close | result=3")
    env.info("▶️ START: autobet")
    env.error("❌ FAIL: autobet | boom")
    for i in range(3):
        env.warning(f"odds fixture {1000 + i} empty api_key=SECRET123")
    try:
        raise ValueError("bad")
    except ValueError:
        env.exception("parse failed")

    lines = [json.loads(x) for x in open(tmp_path / 'ops.jsonl', encoding='utf-8')]
    assert all('обычная' not in x.get('msg', '') for x in lines)
    assert not any('SECRET123' in json.dumps(x) for x in lines)

    s = od.summarize_logs(lines)
    jobs = {j['job']: j for j in s['jobs']}
    assert jobs['clv_close']['finished'] == 1 and jobs['clv_close']['last_ok']
    assert jobs['autobet']['started'] == 1 and jobs['autobet']['finished'] == 0
    warn = [i for i in s['issues'] if 'odds fixture' in i['example']]
    assert len(warn) == 1 and warn[0]['count'] == 3          # номера матчей схлопнуты
    err = [i for i in s['issues'] if i['example'] == 'parse failed'][0]
    assert err['exc'] == 'ValueError: bad' and err['where']
    assert s['issues'][0]['level'] == 'ERROR'                 # ошибки первыми


def test_build_digest_has_clv_and_logs(env):
    m = {'fixture_id': 7, 'home': 'H', 'away': 'A', 'league': 'Premier League',
         'match_time': '14.12.2026 18:00', 'source': 'market_value',
         'best_bet': {'label': 'П1', 'type': 'П1', 'odds': 2.1, 'bookmaker': 'Bet365'}}
    assert ct.record_pick(m, now=datetime(2026, 12, 13, tzinfo=timezone.utc))
    env.warning("something odd")
    d = od.build_digest(7, now=datetime(2026, 12, 16, tzinfo=timezone.utc))
    assert d['clv']['period']['n'] == 1
    assert d['clv']['by_source']['market_value']['n'] == 1
    assert d['clv']['started_without_closing_line'] == 1
    assert d['clv']['picks'][0]['fixture_id'] == 7
    assert 'CLV-отчёт' in d['clv']['report_text']
    assert d['logs']['warnings'] >= 1
    json.dumps(d)                                             # сериализуется
