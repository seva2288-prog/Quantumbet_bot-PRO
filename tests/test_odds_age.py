# -*- coding: utf-8 -*-
"""Возраст кэфов, «брать от», расписание автопоиска и честное закрытие CLV. Без сети."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.config import Config
from botcore import clv_tracker as ct
from botcore import line_watch, odds_age, paper, probable, routes_search, strat_combined
from botcore.football_api import FootballAPI

UTC = timezone.utc
NOW = datetime(2026, 12, 23, 12, 40, tzinfo=UTC)


def odds(updated=None, **pin):
    pin = {'home': 2.0, 'draw': 3.6, 'away': 4.0, **pin}
    d = {'all_bookmakers': {'Pinnacle': pin, '1xBet': {'home': 2.12, 'draw': 3.6, 'away': 3.9}}}
    if updated:
        d['updated_at'] = updated.strftime(odds_age.FMT)
    return d


def match(fid, kick, fo=None):
    m = {'fixture': {'id': fid, 'date': kick.isoformat(), 'status': {'short': 'NS'}},
         'league': {'id': 39, 'name': 'L'}, 'teams': {'home': {'name': 'H'}, 'away': {'name': 'A'}}}
    if fo:
        m['_preloaded_odds'] = fo
    return m


def test_parse_update_and_age():
    assert odds_age.parse_update('2026-12-23T15:05:00+03:00') == '2026-12-23 12:05:00'
    assert odds_age.parse_update(None) is None
    assert not odds_age.is_stale(odds(NOW - timedelta(minutes=40)), NOW, 75)
    assert odds_age.is_stale(odds(NOW - timedelta(minutes=120)), NOW, 75)
    assert not odds_age.is_stale(odds(NOW - timedelta(minutes=120)), NOW, 0)      # проверка выключена
    assert not odds_age.is_stale(odds(), NOW, 75) and not odds_age.is_stale(None, NOW, 75)


def test_api_responses_carry_update_time(monkeypatch):
    api = FootballAPI()
    api.clear_cache()
    book = {'name': 'Pinnacle', 'bets': [{'id': 1, 'name': 'Match Winner', 'values': [
        {'value': 'Home', 'odd': '2.0'}, {'value': 'Draw', 'odd': '3.6'}, {'value': 'Away', 'odd': '4.0'}]}]}
    item = {'fixture': {'id': 7}, 'update': '2026-12-23T12:05:00+00:00', 'bookmakers': [book]}
    monkeypatch.setattr(api, '_make_request', lambda *a, **k: {'response': [item], 'paging': {'total': 1}})
    assert api.get_match_odds(7)['updated_at'] == '2026-12-23 12:05:00'
    assert api.get_odds_fresh_for_league(39, '2026-12-23')[7]['updated_at'] == '2026-12-23 12:05:00'


def test_min_odds_rounds_up():
    assert odds_age.min_odds(1.80, 2) == 1.84          # 1.836
    assert odds_age.min_odds(2.0, 2) == 2.04           # ровно, без лишней копейки
    assert odds_age.min_odds(None) is None and odds_age.min_odds(0) is None
    assert odds_age.add_min_odds({'market_anchored': True, 'fair_odds': 1.80})['min_odds'] == 1.84
    assert 'min_odds' not in odds_age.add_min_odds({'fair_odds': 1.80})


def test_market_strategies_skip_stale_and_started():
    later = NOW + timedelta(hours=3)
    ms = [match(1, later, odds(NOW - timedelta(minutes=30))),
          match(2, later, odds(NOW - timedelta(hours=3))),
          match(3, NOW - timedelta(minutes=30), odds(NOW - timedelta(minutes=30)))]
    assert [m['fixture']['id'] for m in strat_combined._with_fresh_odds(ms, NOW)] == [1]
    assert odds_age.last_skipped['stale'] == 1


def test_probable_and_paper_skip_stale(monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr(Config, 'MARKET_LEAGUE_IDS', [39])
    monkeypatch.setattr(probable, 'probable_outcomes', lambda *a, **k: pytest.fail('старая линия'))
    m = match(1, now + timedelta(hours=3), odds(now - timedelta(hours=3)))
    assert strat_combined.find_probable_picks([m]) == []
    m['league']['id'] = next(iter(paper.RULES.values()))[0]
    monkeypatch.setattr(paper, 'evaluate', lambda *a: pytest.fail('старая линия'))
    assert paper.record_paper_picks([m], record=lambda *a, **k: True) == 0


def test_late_scan_skips_stale():
    ts = NOW.timestamp()
    rec = {'fid': 1, 'home': 'H', 'away': 'A'}
    fresh, old = odds(NOW - timedelta(minutes=20)), odds(NOW - timedelta(hours=3))
    ok = lambda *a, **k: True
    assert line_watch.late_pick(old, dict(rec), ts + 3600, ts, record=ok) is None
    assert line_watch.late_pick(fresh, dict(rec), ts + 3600, ts, record=ok)['label'] == 'П1'


def test_closing_needs_line_newer_than_pick(tmp_path):
    ct.set_db_path(str(tmp_path / 'clv.db'))
    try:
        kick = NOW + timedelta(hours=2)
        ct.record_pick({'fixture_id': 5, 'home': 'H', 'away': 'A', 'league': 'L', 'source': 'value',
                        'match_time': (kick + timedelta(hours=3)).strftime('%d.%m.%Y %H:%M'),
                        'best_bet': {'type': 'П1', 'label': 'П1', 'odds': 2.12}}, now=NOW)
        at = kick - timedelta(minutes=20)
        assert ct.capture_closing(now=at, fetch=lambda f: odds(NOW - timedelta(minutes=30))) == 0
        assert ct.capture_closing(now=at, fetch=lambda f: odds(NOW + timedelta(minutes=80))) == 1
        with ct._conn() as c:
            r = c.execute('SELECT close_at, clv FROM clv_picks').fetchone()
        assert r['close_at'] == '2026-12-23 14:00:00' and r['clv'] is not None
    finally:
        ct._db_path = None


def test_schedule_times():
    trig = routes_search.auto_search_trigger(['11:40', '21:10'])
    from zoneinfo import ZoneInfo
    msk = ZoneInfo('Europe/Moscow')
    a = trig.get_next_fire_time(None, datetime(2026, 12, 23, 9, 0, tzinfo=msk))
    b = trig.get_next_fire_time(a, a + timedelta(minutes=1))
    assert (a.hour, a.minute, b.hour, b.minute) == (11, 40, 21, 10)
    assert routes_search.auto_search_trigger().get_next_fire_time(None, NOW)


def test_search_asks_again_when_answer_is_old(monkeypatch):
    from botcore import odds_matches
    asked = []
    old, new = odds(NOW - timedelta(hours=4)), odds(NOW - timedelta(minutes=30))
    first, second = odds_age.SEARCH_TIMEZONES

    def batch(lid, day, tz=None):
        asked.append(tz)
        return {1: old, 2: new} if tz == first else {1: new}
    monkeypatch.setattr(odds_matches.football_api, 'get_odds_batch_for_league', batch)
    got = odds_matches._fetch_league_odds(39, '2026-12-23', NOW)
    assert got == {1: new, 2: new} and asked == [first, second]
    asked.clear()
    assert odds_matches._fetch_league_odds(39, '2026-12-28', NOW)[1] is old and asked == [first]   # дальний день


def test_timezone_goes_to_api_and_cache_key(monkeypatch):
    api = FootballAPI()
    api.clear_cache()
    sent = []
    monkeypatch.setattr(api, '_make_request', lambda e, p=None: sent.append(p) or {
        'response': [{'fixture': {'id': 7}, 'update': '2026-12-23T12:05:00+00:00',
                      'bookmakers': [{'name': 'Pinnacle', 'bets': []}]}], 'paging': {'total': 1}})
    api.get_odds_batch_for_league(39, '2026-12-23')
    api.get_odds_batch_for_league(39, '2026-12-23', 'Atlantic/Reykjavik')
    assert 'timezone' not in sent[0] and sent[1]['timezone'] == 'Atlantic/Reykjavik'


def test_fixture_line_changes_timezone(monkeypatch):
    from botcore.football_api import football_api
    sent = []
    monkeypatch.setattr(football_api, '_make_request', lambda e, p=None: sent.append(p['timezone']) or {
        'response': [{'fixture': {'id': 7, 'timestamp': 1}, 'update': '2026-12-23T12:05:00+00:00',
                      'bookmakers': [{'name': 'Pinnacle', 'bets': []}]}]})
    for i in range(8):
        got = ct.fetch_fixture_odds(7, NOW + timedelta(minutes=30 * i))
    assert got['updated_at'] == '2026-12-23 12:05:00' and got['kickoff_ts'] == 1
    assert len(set(sent)) == 8   # повтор только через 4 часа, когда старый ответ API уже истёк
    assert odds_age.fixture_timezone(NOW) == odds_age.fixture_timezone(NOW + timedelta(minutes=10))
    assert all(datetime(2026, m, 1, tzinfo=ZoneInfo(z)).utcoffset() == timedelta(0) for z in sent for m in (1, 7))
