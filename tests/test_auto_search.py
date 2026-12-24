# -*- coding: utf-8 -*-
"""Автопоиск по расписанию и вызов коэффициентов в бумажных стратегиях. Без сети."""
from apscheduler.triggers.cron import CronTrigger

from app.config import Config
from botcore import paper, routes_data, routes_search


def test_auto_search_runs_full_search(monkeypatch):
    calls = []
    monkeypatch.setattr(routes_data, '_quiet_now', lambda: False)
    monkeypatch.setattr(routes_search, 'get_matches_with_factors', lambda: [{'m': 1}, {'m': 2}])
    monkeypatch.setattr(routes_search, 'find_top_matches_with_tm25',
                        lambda ms: calls.append(ms) or [{'source': 'value'}])
    monkeypatch.setattr(routes_search, 'send_telegram', lambda *a, **k: None)
    monkeypatch.setattr(routes_search, 'search_running', False)
    assert routes_search.auto_search_job() == 1
    assert calls == [[{'m': 1}, {'m': 2}]]
    assert routes_search.search_running is False


def test_night_search_is_silent_without_signals(monkeypatch):
    sent, quiet = [], []
    monkeypatch.setattr(routes_data, '_quiet_now', lambda: True)
    monkeypatch.setattr(routes_search, 'get_matches_with_factors', lambda quiet=False, q=quiet: q.append(quiet) or [{}])
    monkeypatch.setattr(routes_search, 'send_telegram', sent.append)
    monkeypatch.setattr(routes_search, 'search_running', False)
    monkeypatch.setattr(routes_search, 'find_top_matches_with_tm25', lambda ms: [])
    assert routes_search.auto_search_job() == 0 and sent == [] and quiet == [True]
    monkeypatch.setattr(routes_search, 'find_top_matches_with_tm25', lambda ms: [{}])
    assert routes_search.auto_search_job() == 1 and len(sent) == 1


def test_auto_search_skips_when_busy(monkeypatch):
    monkeypatch.setattr(routes_search, 'search_running', True)
    monkeypatch.setattr(routes_search, 'get_matches_with_factors',
                        lambda: (_ for _ in ()).throw(AssertionError('не должен запускаться')))
    assert routes_search.auto_search_job() == 'busy'


def test_auto_search_releases_lock_on_error(monkeypatch):
    def boom():
        raise RuntimeError('api down')
    monkeypatch.setattr(routes_data, '_quiet_now', lambda: False)
    monkeypatch.setattr(routes_search, 'get_matches_with_factors', boom)
    monkeypatch.setattr(routes_search, 'search_running', False)
    try:
        routes_search.auto_search_job()
    except RuntimeError:
        pass
    assert routes_search.search_running is False


def test_schedule_hours_are_valid_cron():
    for t in Config.AUTO_SEARCH_TIMES_MSK:
        hour, minute = t.split(':')
        CronTrigger(hour=hour, minute=minute, timezone='Europe/Moscow')


def test_paper_default_odds_uses_client_instance(monkeypatch):
    from botcore import football_api as fa_module
    seen = []
    monkeypatch.setattr(fa_module.football_api, 'get_match_odds', lambda fid: seen.append(fid))
    m = {'fixture': {'id': 77, 'date': '2030-01-05T18:00:00+00:00', 'status': {'short': 'NS'}},
         'league': {'id': next(iter(paper.RULES.values()))[0], 'name': 'L'},
         'teams': {'home': {'name': 'H'}, 'away': {'name': 'A'}}}
    paper.record_paper_picks([m], record=lambda *a, **k: True)
    assert seen == [77]
