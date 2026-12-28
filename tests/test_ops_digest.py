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
    od.set_stats_path(str(tmp_path / 'ops_stats.json'))
    h = od.OpsLogHandler(level=logging.INFO)
    lg = logging.getLogger('test_ops_digest')
    lg.setLevel(logging.INFO)
    lg.addHandler(h)
    yield lg
    lg.removeHandler(h)
    ct._db_path = None
    od._path = None
    od.set_stats_path(None)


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

    assert not any('START' in x.get('msg', '') for x in lines)   # отметки задач — в счётчики

    job_stats, extra = od._stats_since(datetime(2000, 1, 1, tzinfo=timezone.utc))
    s = od.summarize_logs(lines, job_stats=job_stats, extra_counts=extra)
    jobs = {j['job']: j for j in s['jobs']}
    assert jobs['clv_close']['finished'] == 1 and jobs['clv_close']['last_ok']
    assert jobs['autobet']['started'] == 1 and jobs['autobet']['finished'] == 0
    assert jobs['autobet']['failed'] == 1                     # FAIL на уровне ERROR тоже считается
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


class _R:
    def __init__(self, code=200, text='ok'):
        self.status_code, self.text = code, text


def test_split_message_respects_limit():
    text = "\n\n".join(f"Блок {i} " + "x" * 900 for i in range(10))
    parts = od.split_message(text, limit=4000)
    assert len(parts) > 1 and all(len(p) <= 4000 for p in parts)
    assert "".join(parts).replace("\n", "") == text.replace("\n", "")


def test_send_admin_message_only_to_admin(monkeypatch):
    from app.config import Config
    monkeypatch.setattr(Config, 'TELEGRAM_TOKEN', 'T', raising=False)
    monkeypatch.setattr(Config, 'ADMIN_CHAT_ID', '42', raising=False)
    monkeypatch.setattr(Config, 'CHANNEL_ID', '-100', raising=False)
    monkeypatch.setattr(od.time, 'sleep', lambda s: None)
    sent = []
    ok, err = od.send_admin_message("a" * 9000, post=lambda url, json, timeout: sent.append(json) or _R())
    assert ok and err is None
    assert len(sent) == 3 and {m['chat_id'] for m in sent} == {'42'}
    assert sent[0]['text'].startswith(od.HEADER + ' (1/3)')


def test_send_admin_message_html_falls_back_to_plain(monkeypatch):
    from app.config import Config
    monkeypatch.setattr(Config, 'TELEGRAM_TOKEN', 'T', raising=False)
    monkeypatch.setattr(Config, 'ADMIN_CHAT_ID', '42', raising=False)
    monkeypatch.setattr(od.time, 'sleep', lambda s: None)
    sent = []

    def post(url, json, timeout):
        sent.append(json)
        return _R(400, 'bad entity') if json.get('parse_mode') else _R()
    ok, _ = od.send_admin_message("<b>broken", html=True, post=post)
    assert ok and len(sent) == 2 and 'parse_mode' not in sent[1]


def test_repeated_warning_is_capped_but_counted(env, tmp_path, monkeypatch):
    monkeypatch.setattr(od, 'SIG_DAILY_CAP', 5)
    for i in range(40):
        env.warning(f"job skipped: max instances {i}")
    for _ in range(30):
        env.info("▶️ START: var_bets")
    lines = [json.loads(x) for x in open(tmp_path / 'ops.jsonl', encoding='utf-8')]
    assert len(lines) == 5                                    # журнал не раздувается
    d = od.build_digest(7)
    it = [i for i in d['logs']['issues'] if 'job skipped' in i['example']][0]
    assert it['count'] == 40 and it['capped']
    assert d['logs']['warnings'] == 40
    assert {j['job']: j for j in d['logs']['jobs']}['var_bets']['started'] == 30
    assert json.load(open(tmp_path / 'ops_stats.json'))       # счётчики на диске
