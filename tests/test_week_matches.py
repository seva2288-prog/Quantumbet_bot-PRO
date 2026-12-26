# -*- coding: utf-8 -*-
"""Матчи на неделю вперёд: отбор, лимиты на день, повторы, переносы, лента дат. Без сети."""
import copy
from datetime import datetime, timedelta, timezone

import pytest

from botcore import autobet, clv_tracker, lm_helpers, odds_age, odds_matches, routes_data
from botcore import strat_combined as sc
from botcore import week_matches as wm
from botcore.common import app, parse_match_time_to_msk

UTC = timezone.utc


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    wm._cache.clear()
    from botcore import team_logos
    monkeypatch.setattr(team_logos, 'safe_remember', lambda *a, **k: 0)
    yield
    wm._cache.clear()


def fx(fid, kick, lid=39, status='NS'):
    return {'fixture': {'id': fid, 'date': kick.astimezone(wm.MSK).isoformat(), 'timestamp': int(kick.timestamp()),
                        'status': {'short': status}, 'venue': {}},
            'league': {'id': lid, 'name': 'API name'}, 'goals': {'home': None, 'away': None},
            'teams': {'home': {'id': fid * 10, 'name': f'H{fid}'}, 'away': {'id': fid * 10 + 1, 'name': f'A{fid}'}}}


def fill(by_offset):
    """{сдвиг в днях: [матчи]} -> кэш дней."""
    now = wm.msk_now()
    for i in range(-7, 9):
        d = (now + timedelta(days=i)).strftime('%Y-%m-%d')
        wm._cache[d] = (datetime.now().timestamp() + 60, by_offset.get(i, []))


def test_time_with_moscow_offset_is_not_shifted_twice():
    assert parse_match_time_to_msk('2026-12-30T01:30:00+03:00') == '30.12.2026 01:30'
    assert parse_match_time_to_msk('2026-12-29T22:30:00+00:00') == '30.12.2026 01:30'
    assert parse_match_time_to_msk('2026-12-29T22:30:00Z') == '30.12.2026 01:30'


def test_day_request_filters_leagues_and_keeps_old_answer_on_error():
    calls = []
    kick = datetime(2030, 1, 5, 18, tzinfo=UTC)

    def ok(ep, params):
        calls.append(params)
        return {'response': [fx(1, kick), fx(2, kick, lid=99999)]}
    kw = dict(today='2030-01-01')
    assert [f['fixture']['id'] for f in wm.day_fixtures('2030-01-05', request=ok, now_ts=1000, **kw)] == [1]
    wm.day_fixtures('2030-01-05', request=ok, now_ts=1100, **kw)
    assert calls == [{'date': '2030-01-05', 'timezone': 'Europe/Moscow'}]
    assert len(wm.day_fixtures('2030-01-05', request=lambda *a: None, now_ts=99999, **kw)) == 1
    assert wm.day_fixtures('2030-01-06', request=lambda *a: None, now_ts=1000, **kw) is None


def test_search_takes_far_matches_only_with_fresh_odds(monkeypatch):
    now = datetime.now(UTC)
    ago = lambda m: (now - timedelta(minutes=m)).strftime(odds_age.FMT)
    far = now + timedelta(days=4)
    fill({4: [fx(1, far), fx(2, far), fx(3, far)], 5: [fx(4, far + timedelta(days=1), status='PST')]})
    odds = {1: {'best_odds': 2, 'updated_at': ago(20)}, 2: {'best_odds': 2, 'updated_at': ago(600)}}
    batches, forms = [], []
    monkeypatch.setattr(odds_matches.football_api, 'get_odds_batch_for_league',
                        lambda lid, d, tz=None: batches.append((lid, d)) or odds)
    monkeypatch.setattr(odds_matches.football_api, 'get_form', lambda t: forms.append(t) or {})
    monkeypatch.setattr(odds_matches.football_api, 'get_injuries', lambda t: [])
    monkeypatch.setattr(odds_matches, 'send_telegram', lambda *a, **k: 1 / 0)      # quiet: без сообщений
    monkeypatch.setattr(wm, 'sync_kickoffs', lambda f: 0)
    got = odds_matches.get_matches_with_factors(quiet=True)
    assert [m['fixture']['id'] for m in got] == [1]
    assert got[0]['_days_ahead'] >= 3 and got[0]['_preloaded_odds'] is odds[1]
    assert batches == [(39, far.strftime('%Y-%m-%d'))] and forms == [10, 11]
    assert wm.last_search == {'total': 3, 'waiting': 2}


def pick(m, source):
    fid = m['fixture']['id']
    return {'fixture_id': fid, 'source': source, 'home': 'H', 'away': 'A',
            'best_bet': {'label': 'П1', 'type': 'П1', 'odds': 2.0, 'ev': 3, 'market_anchored': True}}


def test_limits_are_per_day_and_taken_matches_skipped(monkeypatch):
    seen = []
    monkeypatch.setattr(sc, 'find_value_matches',
                        lambda ms: seen.append([m['fixture']['id'] for m in ms]) or [pick(m, 'value') for m in ms])
    monkeypatch.setattr(sc, 'find_tm25_matches', lambda ms: [])
    monkeypatch.setattr(sc, 'find_top_matches', lambda ms: [])
    monkeypatch.setattr(sc.strategy_auto, 'split_picks', lambda p: p)
    monkeypatch.setattr(sc.Config, 'MARKET_ANCHOR_ENABLED', True, raising=False)
    monkeypatch.setattr(sc.Config, 'MARKET_MAX_PICKS', 1, raising=False)
    kick = datetime.now(UTC) + timedelta(days=1)
    ms = [{**fx(i, kick), '_days_ahead': d, '_preloaded_odds': {'best_odds': 2}}
          for i, d in ((1, 0), (2, 0), (3, 4), (4, 4))]
    picks = sc.find_market_picks(ms, exclude=[{'fixture_id': 1}])
    assert seen == [[2], [3, 4]]
    assert [p['fixture_id'] for p in picks] == [2, 3]


def test_paper_gets_only_nearest_day_and_pending_bets_are_excluded(monkeypatch):
    from botcore import asian, paper
    got = {}
    monkeypatch.setattr(sc, 'snapshot_odds_for_upcoming', lambda *a, **k: 0)
    monkeypatch.setattr(sc, 'find_line_movement_matches', lambda m: [])
    monkeypatch.setattr(sc, 'find_market_picks', lambda m, exclude=(): got.update(ex=exclude) or [])
    monkeypatch.setattr(sc, 'find_probable_picks', lambda m, exclude=(): [])
    monkeypatch.setattr(sc.storage, 'load_history', lambda: [{'fixture_id': 5, 'result': 'pending'},
                                                             {'fixture_id': 6, 'result': 'win'}])
    monkeypatch.setattr(paper, 'record_paper_picks', lambda m: got.update(paper=m))
    monkeypatch.setattr(asian, 'record_picks', lambda m: got.update(asian=m))
    sc.find_top_matches_with_tm25([{'id': 1, '_days_ahead': 0}, {'id': 2, '_days_ahead': 3}])
    assert got['ex'] == [{'fixture_id': 5}]
    assert [m['id'] for m in got['paper']] == [m['id'] for m in got['asian']] == [1]


class FakeStorage:
    def __init__(self, **d): self.d = d
    def load_history(self): return copy.deepcopy(self.d['history'])
    def save_history(self, x): self.d['history'] = x
    def autobet_load_all(self): return copy.deepcopy(self.d['auto'])
    def autobet_save_all(self, x): self.d['auto'] = x
    def load_cache(self): return copy.deepcopy(self.d['cache'])
    def save_cache(self, x): self.d['cache'] = x


def test_moved_match_updates_bet_everywhere(tmp_path, monkeypatch):
    old, new = '05.01.2030 18:00', '05.01.2030 21:30'
    kick = datetime(2030, 1, 5, 18, 30, tzinfo=UTC)
    monkeypatch.setattr(clv_tracker, '_db_path', None)
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    clv_tracker.record_pick({'fixture_id': 1, 'match_time': old, 'best_bet': {'type': 'П1', 'odds': 2.0}}, source='value')
    bet = {'fixture_id': 1, 'home': 'H', 'away': 'A', 'match_time': old, 'result': 'pending'}
    st = FakeStorage(history=[bet, {**bet, 'result': 'win'}], auto=[{**bet, 'match_key': 'H_A_' + old}],
                     cache={'top_matches': [{**bet}]})
    assert wm.sync_kickoffs([fx(1, kick)], storage=st) == 1
    assert [b['match_time'] for b in st.d['history']] == [new, old]          # рассчитанную не трогаем
    assert st.d['auto'][0]['match_key'] == 'H_A_' + new and st.d['cache']['top_matches'][0]['match_time'] == new
    with clv_tracker._conn() as c:
        assert c.execute('SELECT kickoff_utc FROM clv_picks').fetchone()[0] == '2030-01-05 18:30:00'
    assert wm.sync_kickoffs([fx(1, kick)], storage=st) == 0


def test_not_started():
    now = datetime.now() + timedelta(hours=3)
    assert autobet.not_started((now + timedelta(days=3)).strftime('%d.%m.%Y %H:%M'))
    assert not autobet.not_started((now - timedelta(hours=1)).strftime('%d.%m.%Y %H:%M'))
    assert not autobet.not_started('?') and not autobet.not_started(None)


def test_week_view_has_empty_days_and_bets():
    kick = datetime.now(UTC) + timedelta(days=3)
    fill({3: [fx(2, kick + timedelta(minutes=1)), fx(1, kick)]})
    v = wm.week_view(back=2, ahead=7, history=[{'fixture_id': 1, 'bet': 'П1', 'odds': 2.1, 'result': 'pending'}])
    assert len(v['dates']) == 10 and v['dates'][2]['date'] == v['today'] and v['failed_dates'] == []
    assert v['dates'][5] == {'date': v['dates'][5]['date'], 'matches': 2, 'bets': 1}
    assert [m['fixture_id'] for m in v['matches']] == [1, 2]
    assert v['matches'][0]['bet']['odds'] == 2.1 and v['matches'][1]['bet'] is None


def health(monkeypatch, token='t'):
    monkeypatch.setattr('botcore.common.ADMIN_TOKEN', token)
    monkeypatch.setattr(routes_data.storage, 'get_snapshots_since', lambda c: [])
    return app.test_client().get('/api/bot_health', headers={'X-Admin-Token': token}).get_json()


def test_health_no_matches_is_not_an_alarm(monkeypatch):
    fill({4: [fx(1, datetime.now(UTC) + timedelta(days=4))]})
    h = health(monkeypatch)
    assert not any('Снимк' in w for w in h['warnings']) and 'нет предстоящих матчей, ближайшие' in h['note']


def test_health_still_warns_when_matches_exist_or_api_is_down(monkeypatch):
    fill({1: [fx(1, datetime.now(UTC) + timedelta(days=1))]})
    assert any('Снимков за сутки нет' in w for w in health(monkeypatch)['warnings'])
    monkeypatch.setattr(wm, 'day_fixtures', lambda *a, **k: None)
    assert any('Снимков за сутки нет' in w for w in health(monkeypatch)['warnings'])


def test_cached_picks_for_unplayed_matches_survive_next_search(monkeypatch):
    later = (datetime.now() + timedelta(days=3)).strftime('%d.%m.%Y %H:%M')
    st = {'top_matches': [{'fixture_id': 1, 'match_time': later}, {'fixture_id': 2, 'match_time': '01.01.2020 18:00'}]}
    monkeypatch.setattr(lm_helpers.storage, 'load_cache', lambda: st)
    monkeypatch.setattr(lm_helpers.storage, 'save_cache', lambda c: None)
    monkeypatch.setattr(lm_helpers, '_save_signals', lambda p: None)
    monkeypatch.setattr(lm_helpers.autobet_manager, 'place_bets_from_cache', lambda: 0)
    monkeypatch.setattr(clv_tracker, 'record_pick', lambda *a, **k: True)
    lm_helpers._persist_lm_picks([{'fixture_id': 3, 'match_time': later, 'best_bet': {}}])
    assert [m['fixture_id'] for m in st['top_matches']] == [3, 1]
