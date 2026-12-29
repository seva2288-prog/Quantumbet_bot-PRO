# -*- coding: utf-8 -*-
"""Автопереключение стратегий: пороги, переходы, ручной откат, запись по режимам. Без сети."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from botcore import app_tools, asian, autobet, clv_tracker, late85, lm_helpers, strategy_auto as sa
from botcore import cards_paper, live_probable, var_bets
import botcore.routes_app  # noqa: F401  (маршруты — до первого запроса к app)
import botcore.strat_combined as sc

MON = datetime(2030, 1, 7, 7, 15, tzinfo=timezone.utc)       # понедельник, 10:15 МСК


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    sa.set_path(str(tmp_path / 'state.json'))
    cards_paper.set_path(str(tmp_path / 'cards.json'))
    var_bets.set_path(str(tmp_path / 'var.json'))
    monkeypatch.setattr(live_probable, '_load', lambda: {})
    monkeypatch.setattr(late85, '_load', lambda: {})
    monkeypatch.setattr(app_tools, 'add_review', lambda *a, **k: True)
    monkeypatch.setattr(clv_tracker, 'settle_results', lambda *a, **k: 0)
    yield
    sa.set_path(None)
    cards_paper.set_path(None)
    var_bets.set_path(None)


def fill(source, clvs, start=1, close='Pinnacle', at='2030-01-01 00:00:00', per_match=1):
    with clv_tracker._conn() as c:
        for i, v in enumerate(clvs):
            c.execute("INSERT INTO clv_picks (created_at, source, fixture_id, kickoff_utc, selection, odds_taken,"
                      " close_source, close_final, clv, result, profit) VALUES (?,?,?,?,?,2.0,?,1,?,?,?)",
                      (at, source, start + i // per_match, at, f'S{i}', close, v,
                       'win' if i % 2 else 'loss', 1.0 if i % 2 else -1.0))


def wave(mean, n, amp=4.0):
    return [mean + (amp if i % 2 else -amp) for i in range(n)]


def test_paper_promoted_only_with_sample_and_significance():
    fill('paper_asian_ah', wave(3, 60))            # t ≈ 5.8
    fill('paper_asian_tot', wave(3, 40))           # мало матчей
    fill('paper_late_value', wave(1.1, 50))        # CLV > 1%, но t ≈ 1.9
    changes, _ = sa.evaluate(MON)
    assert [(c['key'], c['next_mode']) for c in changes] == [('asian_ah', 'real')]
    assert (sa.mode('asian_ah'), sa.mode('asian_tot'), sa.mode('late_value')) == ('real', 'paper', 'paper')
    assert sa.mode_of_source('paper_asian_ah') == 'real'


def test_negative_real_goes_to_paper_then_off():
    fill('value', wave(-4, 30))
    fill('paper_dc_pair', wave(-6, 120), per_match=2)
    changes, _ = sa.evaluate(MON)
    assert {c['key']: c['next_mode'] for c in changes} == {'value': 'paper', 'dc_pair': 'off'}
    assert sa.evaluate(MON + timedelta(days=7))[0] == []       # старая выборка больше не считается
    fill('paper_value', wave(-4, 50), start=500, at='2030-01-09 00:00:00')
    assert [c['next_mode'] for c in sa.evaluate(MON + timedelta(days=14))[0]] == ['off']


def test_two_bets_on_match_are_one_observation_and_only_pinnacle_counts():
    fill('paper_dc_pair', wave(3, 60), per_match=2)
    assert sa.stats(sa.rows_for('dc_pair'))['n_clv'] == 30
    fill('paper_asian_ah', wave(3, 60), close='consensus(5)')
    assert sa.stats(sa.rows_for('asian_ah'))['n_clv'] == 0


def test_roi_veto_blocks_promotion():
    s = {'n_clv': 80, 'clv': 3.0, 't_clv': 5.0, 'n_roi': 80, 'roi': -30.0, 't_roi': -2.4}
    assert sa.decide('asian_ah', 'paper', s)[0] == 'paper'
    assert sa.decide('asian_ah', 'paper', {**s, 't_roi': -0.5})[0] == 'real'


def test_manual_mode_is_kept_until_released():
    fill('paper_dc_pair', wave(-6, 60))
    sa.set_mode('dc_pair', 'paper')                 # тот же режим: закрепили, выборка цела
    changes, rows = sa.evaluate(MON)
    assert changes == [] and sa.mode('dc_pair') == 'paper'
    assert 'Закреплены вручную' in sa.format_message(changes, rows)
    sa.release('dc_pair')
    sa.set_auto(False)
    assert sa.evaluate(MON)[0] == []
    sa.set_auto(True)
    assert len(sa.evaluate(MON)[0]) == 1 and sa.mode('dc_pair') == 'off'
    sa.set_mode('dc_pair', 'real')                  # откат
    assert sa.overview()['log'][0]['by'] == 'manual'
    with pytest.raises(ValueError):
        sa.set_mode('dc_pair', 'x')


def test_weekly_job_runs_once_on_monday_and_catches_up():
    sent = []
    fill('paper_asian_ah', wave(3, 60))
    assert sa.weekly_job(MON + timedelta(days=1), sent.append) is None     # первый запуск ждёт понедельника
    assert sa.weekly_job(MON, sent.append) == 1
    assert 'Азиатская фора: бумага → реальные ставки' in sent[0]
    assert sa.weekly_job(MON + timedelta(hours=1), sent.append) is None
    assert sa.weekly_job(MON + timedelta(days=7), sent.append) == 0
    assert 'Переключений нет' in sent[1]
    assert sa.weekly_job(MON + timedelta(days=15), sent.append) == 0       # понедельник пропущен


def test_broken_state_never_enables_bets(tmp_path):
    (tmp_path / 'state.json').write_text('{oops')
    assert sa.mode('value') == 'paper'
    with pytest.raises(ValueError):
        sa.evaluate(MON)
    assert (tmp_path / 'state.json').read_text() == '{oops'


def test_journal_strategies_use_roi(monkeypatch):
    ts = datetime(2030, 1, 2, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(live_probable, '_load', lambda: {
        str(i): {'picks': {'П1': {'ts': ts, 'odds': 1.6, 'result': 'won' if i % 5 else 'lost'}},
                 'ht2': {'ts': ts, 'odds': None, 'result': 'won'}} for i in range(150)})
    assert [c['key'] for c in sa.evaluate(MON)[0]] == ['live_probable']     # 80% при 1.6: ROI +28%
    assert sa.stats(sa.rows_for('ht2'))['n_roi'] == 0                       # без кэфа не считается
    sent = []
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda t: sent.append(t) or True)
    assert sa.push('live_probable', 'x') and not sa.push('ht2', 'x') and len(sent) == 1


def test_live71_waits_for_150_matches_then_pushes(monkeypatch):
    ts = datetime(2030, 1, 2, tzinfo=timezone.utc).timestamp()
    data = {str(i): {'l71': {'ts': ts, 'odds': 1.5, 'result': 'won' if i % 5 else 'lost'}} for i in range(149)}
    monkeypatch.setattr(live_probable, '_load', lambda: data)
    sent = []
    monkeypatch.setattr(app_tools, 'notify_admin_plain', lambda t: sent.append(t) or True)
    assert sa.evaluate(MON)[0] == [] and not sa.push('live71', 'x')         # 80% при 1.5, но матчей мало
    data['149'] = {'l71': {'ts': ts, 'odds': 1.5, 'result': 'won'}}
    assert [(c['key'], c['next_mode']) for c in sa.evaluate(MON + timedelta(days=7))[0]] == [('live71', 'real')]
    assert sa.push('live71', 'x') and len(sent) == 1


def test_other_journals_are_read(monkeypatch):
    with open(cards_paper._file(), 'w') as f:
        json.dump({'version': cards_paper.VERSION, 'referees': {}, 'picks': [
            {'fid': 1, 'at': '2030-01-02 10:00', 'source': 'paper_cards', 'odds': 2.0, 'clv': 1.5, 'result': 'win'},
            {'fid': 1, 'at': '2030-01-02 10:00', 'source': 'paper_cards_inv', 'odds': 1.8, 'result': 'loss'}]}, f)
    with open(var_bets._file(), 'w') as f:
        json.dump({'bets': [{'id': '1:var', 'fixture_id': '1', 'at': '2030-01-02T10:00:00', 'line': '0.5',
                             'odds': {'h1_over': 2.0, 'h1_under': 1.7}, 'ht': [1, 0], 'status': 'settled'}]}, f)
    monkeypatch.setattr(late85, '_load', lambda: {
        '1': {'signal': True, 'at85_at': '2030-01-02T20:00', 'at85': {'over': 2.5, 'score': [0, 0]}, 'ft': [1, 0]},
        '2': {'signal': True, 'at85_at': '2030-01-02T20:00', 'at85': {'over': 2.0, 'score': [0, 0]}, 'ft': [1, 0]}})
    assert sa.rows_for('cards') == [{'fid': 1, 'clv': 1.5, 'profit': 1.0}]
    assert sa.rows_for('cards_inv')[0]['profit'] == -1.0
    assert sa.rows_for('var_over')[0]['profit'] == 1.0 and sa.rows_for('var_under')[0]['profit'] == -1.0
    assert sa.rows_for('late85') == [{'fid': '1', 'clv': None, 'profit': 1.5}]    # ниже порога кэфа — не сигнал
    assert sa.rows_for('cards', '2030-01-03 00:00:00') == []


# ------------------------------------------------------------
# запись ставки в нужном режиме
# ------------------------------------------------------------
class Store:
    def __init__(self):
        self.history, self.cache, self.bets = [], {}, []

    def load_history(self): return json.loads(json.dumps(self.history))
    def save_history(self, h): self.history = h
    def load_cache(self): return dict(self.cache)
    def save_cache(self, c): self.cache = c


@pytest.fixture
def store(monkeypatch):
    st, st.sent = Store(), []
    monkeypatch.setattr(lm_helpers, 'storage', st)
    monkeypatch.setattr(lm_helpers, 'send_telegram', st.sent.append)
    monkeypatch.setattr(lm_helpers.autobet_manager, 'place_bet', lambda m: st.bets.append(m) or True)
    monkeypatch.setattr(lm_helpers.autobet_manager, 'place_bets_from_cache', lambda: 0)
    return st


def sources():
    with clv_tracker._conn() as c:
        return [(r['fixture_id'], r['source']) for r in c.execute('SELECT * FROM clv_picks ORDER BY id')]


M = {'fixture_id': 7, 'home': 'A', 'away': 'B', 'league': 'L', 'league_id': 39, 'match_time': '05.01.2040 21:00'}
BB = {'type': 'asian', 'label': 'Ф1 -0.25', 'odds': 2.0, 'bookmaker': 'Bet365', 'prob': 52.0}


def test_submit_by_mode(store):
    assert sa.submit(M, 'paper_asian_ah', BB) and not store.history
    sa.set_mode('asian_ah', 'real')
    assert not sa.submit(M, 'paper_asian_ah', BB)                  # уже записана на бумаге
    assert sa.submit({**M, 'fixture_id': 8, 'home': 'C'}, 'paper_asian_ah', BB)
    assert len(store.history) == len(store.sent) == len(store.bets) == 1
    assert store.history[0]['source'] == 'asian_ah' and store.history[0]['ev'] == 4.0
    assert 'Азиатская фора' in store.sent[0]
    sa.set_mode('late_value', 'real')                              # на матч 8 сигнал уже есть -> бумага
    assert sa.submit({**M, 'fixture_id': 8, 'home': 'C'}, 'paper_late_value', {**BB, 'type': 'П1', 'label': 'П1'})
    assert len(store.history) == 1
    sa.set_mode('asian_ah', 'off')
    assert not sa.submit({**M, 'fixture_id': 9}, 'paper_asian_ah', BB)
    assert sources() == [(7, 'paper_asian_ah'), (8, 'asian_ah'), (8, 'paper_late_value')]
    lm_helpers._persist_lm_picks([{**M, 'fixture_id': 20, 'home': 'X', 'source': 'value',
                                   'best_bet': {**BB, 'type': 'П1', 'label': 'П1'}}])
    assert [m['fixture_id'] for m in store.cache['top_matches']] == [20, 8]   # новый поиск сигнал не стёр


def test_demoted_strategy_frees_the_match(monkeypatch):
    def mk(source, ev):
        return {**M, 'source': source, 'best_bet': {'label': 'П1', 'type': 'П1', 'odds': 2.0, 'ev': ev,
                                                    'market_anchored': True}}
    monkeypatch.setattr(sc, 'find_value_matches', lambda m: [mk('value', 9.0)])
    monkeypatch.setattr(sc, 'find_tm25_matches', lambda m: [])
    monkeypatch.setattr(sc, 'find_top_matches', lambda m: [mk('70_percent', 3.0)])
    monkeypatch.setattr(sc.Config, 'MARKET_ANCHOR_ENABLED', True, raising=False)
    assert [p['source'] for p in sc.find_market_picks([])] == ['value']
    sa.set_mode('value', 'paper')
    assert [p['source'] for p in sc.find_market_picks([])] == ['70_percent']
    assert sources() == [(7, 'paper_value')]


def test_settle_asian_and_btts_no():
    assert autobet.settle_bet('Ф1 -0.25', 1, 1, 2.0, 10) == ('loss', -5.0)
    assert autobet.settle_bet('ТБ 2.75', 2, 1, 2.0, 10, bet_type='asian') == ('win', 5.0)
    assert autobet.settle_bet('ТБ 3', 2, 1, 2.0, 10) == ('push', 0.0)
    assert autobet.settle_bet('П2 📉', 1, 1, 3.0, 10, bet_type='lm_2')[0] == 'loss'
    assert autobet.settle_bet('ОБЗ нет', 1, 0, 1.9, 10) == ('win', 9.0)
    assert autobet.determine_bet_result('btts_no', 1, 1) == 'loss'


def test_api(monkeypatch):
    from botcore import common
    monkeypatch.setattr(common, 'ADMIN_TOKEN', 't')
    c, h = common.app.test_client(), {'X-Admin-Token': 't'}
    r = c.post('/api/strategies', json={'key': 'value', 'mode': 'off'}, headers=h)
    assert {s['key']: s['mode'] for s in r.get_json()['strategies']}['value'] == 'off'
    assert c.post('/api/strategies', json={'key': 'zzz', 'mode': 'off'}, headers=h).status_code == 400
    assert c.post('/api/strategies', json={'enabled': False}, headers=h).get_json()['auto'] is False
