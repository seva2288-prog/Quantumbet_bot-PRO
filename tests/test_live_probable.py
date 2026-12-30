# -*- coding: utf-8 -*-
"""«Вероятные исходы» в лайве: модель по счёту/минуте/красным, вердикт, задача и бумажный журнал. Без сети."""
import pytest

from botcore import late85, line_watch, live_extras, live_probable as lp, my_bets


@pytest.fixture(autouse=True)
def tmp_files(tmp_path):
    lp.set_path(str(tmp_path / 'lp.json'))
    line_watch.set_path(str(tmp_path / 'line.json'))
    late85.set_path(str(tmp_path / 'l85.json'))
    my_bets.set_db_path(str(tmp_path / 'my.db'))
    yield
    lp.set_path(None)
    line_watch.set_path(None)


def test_remaining_steps():
    assert lp.remaining_steps('HT', 45)[0] == (46, 1.0)
    assert lp.remaining_steps('1H', 45)[:2] == [(45, 0.5), (46, 1.0)]
    assert lp.remaining_steps('1H', 20)[0] == (20, 0.5) and lp.remaining_steps('1H', 20)[-1] == (90, 1.0)
    assert lp.remaining_steps('2H', 93) == [(90, 0.5)]
    assert lp.remaining_steps('FT', 90) == []
    full = sum(lp.minute_share(m) for m in range(1, 91))
    assert abs(full - 1.0) < 0.01


def test_distribution_matches_prematch_total():
    dist = lp.final_distribution(1.5, 1.2, 0, 0, 'NS', 0)
    assert abs(sum(dist.values()) - 1) < 1e-6
    mean = sum((h + a) * p for (h, a), p in dist.items())
    assert 2.55 < mean < 2.85          # ≈ λ1 + λ2 с небольшими поправками на счёт


def test_outcomes_late_lead():
    dist = lp.final_distribution(1.4, 1.2, 1, 0, '2H', 88)
    pr = lp.outcome_probs(dist, 1, 0)
    assert pr['П1'] > 0.85 and pr['1X'] > 0.95
    assert 'ТБ 1.5' in pr and 'ТБ 0.5' not in pr         # решённые линии не считаем
    assert 'ОБЗ' in pr
    pr2 = lp.outcome_probs(lp.final_distribution(1.4, 1.2, 1, 1, '2H', 60), 1, 1)
    assert 'ОБЗ' not in pr2                               # обе уже забили


def test_red_card_shifts_probabilities():
    base = lp.outcome_probs(lp.final_distribution(1.4, 1.2, 0, 0, '1H', 30), 0, 0)
    red = lp.outcome_probs(lp.final_distribution(1.4, 1.2, 0, 0, '1H', 30, red_h=1), 0, 0)
    assert red['П1'] < base['П1'] - 0.08 and red['П2'] > base['П2'] + 0.08


def _odds_for(label_price):
    o = {'1x2': {}, 'ou': {}, 'btts': {}}
    for label, price in label_price.items():
        if label in ('П1', 'X', 'П2'):
            o['1x2'][{'П1': '1', 'X': 'X', 'П2': '2'}[label]] = price
        elif label.startswith(('ТБ', 'ТМ')):
            o['ou'].setdefault(label.split()[1], {})['over' if label.startswith('ТБ') else 'under'] = price
    return o


def _fair(label, *args, **kw):
    pr = lp.outcome_probs(lp.final_distribution(*args, **kw), args[2], args[3])
    return pr[label]


def test_evaluate_verdicts():
    args = (1.4, 1.2, 1, 0, '2H', 70)
    p = _fair('ТМ 2.5', *args)
    assert p > 0.6
    over = 1 / (1 - p) * 0.95               # линия «как у конторы», маржа ~5%
    # кэф на ТМ 2.5 выше честного на 6%
    odds = _odds_for({'ТМ 2.5': round(1.06 / p, 2), 'ТБ 2.5': round(over, 2)})
    res = lp.evaluate(*args, odds=odds)
    row = next(r for r in res['outcomes'] if r['label'] == 'ТМ 2.5')
    assert row['verdict'] == 'bet' and res['best']['label'] == 'ТМ 2.5'
    assert 5 <= row['edge'] <= 7
    # удаление: только для справки
    p_red = _fair('ТМ 2.5', *args, red_h=1)
    res = lp.evaluate(*args, red_h=1, odds=_odds_for({'ТМ 2.5': round(1.06 / p_red, 2), 'ТБ 2.5': 3.0}))
    assert next(r for r in res['outcomes'] if r['label'] == 'ТМ 2.5')['verdict'] == 'red' and res['best'] is None
    # после 85'
    late = (1.4, 1.2, 1, 1, '2H', 87)
    p_late = _fair('ТМ 2.5', *late)
    res = lp.evaluate(*late, odds=_odds_for({'ТМ 2.5': round(1.06 / p_late, 2), 'ТБ 2.5': 8.0}))
    assert next(r for r in res['outcomes'] if r['label'] == 'ТМ 2.5')['verdict'] == 'late'
    # перевес 30%: подозрительно
    res = lp.evaluate(*args, odds=_odds_for({'ТМ 2.5': round(1.3 / p, 2)}))
    assert next(r for r in res['outcomes'] if r['label'] == 'ТМ 2.5')['verdict'] == 'suspicious'
    # лайв-линия видит матч совсем иначе
    res = lp.evaluate(*args, odds=_odds_for({'ТМ 2.5': round(1.06 / p, 2), 'ТБ 2.5': 1.25}))
    assert next(r for r in res['outcomes'] if r['label'] == 'ТМ 2.5')['verdict'] == 'disagree'
    # без кэфов
    res = lp.evaluate(*args, odds={})
    assert all(r['verdict'] == 'no_price' for r in res['outcomes']) and res['best'] is None


def _fixture(fid, short, el, h, a, events=None):
    return {'fixture': {'id': fid, 'status': {'short': short, 'elapsed': el}},
            'league': {'id': 39}, 'teams': {'home': {'id': 1, 'name': 'Home'}, 'away': {'id': 2, 'name': 'Away'}},
            'goals': {'home': h, 'away': a}, 'score': {'fulltime': {'home': h, 'away': a}}, 'events': events or []}


def test_job_records_and_settles_paper_pick():
    args = (1.4, 1.2, 1, 0, '2H', 70)
    p = _fair('ТМ 2.5', *args)
    live_odds = _odds_for({'ТМ 2.5': round(1.06 / p, 2), 'ТБ 2.5': round(1 / (1 - p) * 0.95, 2)})
    state = {'fx': [_fixture(101, '2H', 70, 1, 0)], 'ids': []}

    def request(ep, params):
        if ep == '/fixtures' and 'live' in params:
            return {'response': state['fx']}
        if ep == '/odds/live':
            return {'response': [{'fixture': {'id': 101}, 'odds': []}]}
        if ep == '/fixtures' and 'ids' in params:
            return {'response': state['ids']}
        return {}

    n = lp.live_probable_job(request=request, parse_live=lambda r: (live_odds, []),
                             pre_fetch=lambda fid: {'lh': 1.4, 'la': 1.2, 'source': 'Pinnacle'}, now_ts=1000)
    assert n == 1
    cards = lp.cards_for([101], now_ts=1100)
    assert cards[101]['outcomes'] and cards[101]['paper'][0]['label'] == 'ТМ 2.5'
    assert lp.cards_for([101], now_ts=1000 + lp.FRESH_S + 1) == {}
    # повторный проход не дублирует сигнал
    assert lp.live_probable_job(request=request, parse_live=lambda r: (live_odds, []),
                                pre_fetch=lambda fid: None, now_ts=1200) == 0
    # матч закончился 2:0 -> ТМ 2.5 зашла
    state['fx'] = []
    state['ids'] = [_fixture(101, 'FT', 90, 2, 0)]
    lp.live_probable_job(request=request, parse_live=lambda r: (live_odds, []), now_ts=1300)
    rep = lp.paper_report(days=30, now_ts=1400)
    assert rep['n'] == 1 and rep['hits'] == 1 and rep['roi'] > 0
    assert rep['recent'][0]['result'] == 'won'


def test_red_cards_from_events():
    ev = [{'type': 'Card', 'detail': 'Red Card', 'team': {'id': 2}},
          {'type': 'Card', 'detail': 'Yellow Card', 'team': {'id': 1}},
          {'type': 'Card', 'detail': 'Second Yellow card', 'team': {'id': 1}}]
    assert lp.red_cards(_fixture(1, '2H', 50, 0, 0, ev)) == (1, 1)


def test_pre_from_line_watch():
    line_watch._save({'5': {'ts': 2000, 'points': [[1000, 2.0, 3.6, 3.9, 1.9, 1.95],
                                                   [3000, 1.5, 4.5, 7.0, 1.6, 2.4]]}}, 2000)
    pre = lp.pre_from_line_watch(5)
    assert pre['source'] == 'Pinnacle' and pre['lh'] > pre['la']      # точка после начала не берётся
    assert pre['lh'] + pre['la'] < 3.0


def test_enrich_live_adds_block():
    args = (1.4, 1.2, 0, 0, '1H', 20)
    lp._save({'7': {'home': 'H', 'away': 'A', 'ts': 10, 'picks': {},
                    'last': {'ts': 10 ** 10, 'period': '1H', 'minute': 20, 'score': [0, 0], 'red': [0, 0],
                             'has_odds': False, 'outcomes': lp.evaluate(*args)['outcomes']}}})
    items = [{'fixture_id': 7, 'is_live': False, 'score': None}]
    import time
    orig = time.time
    try:
        time.time = lambda: 10 ** 10 + 5
        live_extras.enrich_live(items, request=lambda *a: {})
    finally:
        time.time = orig
    assert items[0]['live_probable']['outcomes']


def test_ht2_favourite_comeback_paper(tmp_path):
    lp.set_path(str(tmp_path / 'lp.json'))
    live_odds = _odds_for({'П1': 9.0})
    state = {'fx': [_fixture(202, 'HT', 45, 0, 2)], 'ids': []}

    def request(ep, params):
        if ep == '/fixtures' and 'live' in params:
            return {'response': state['fx']}
        if ep == '/odds/live':
            return {'response': [{'fixture': {'id': 202}, 'odds': []}]}
        if ep == '/fixtures' and 'ids' in params:
            return {'response': state['ids']}
        return {}

    pre = {'lh': 2.0, 'la': 0.8, 'p_home': 0.62, 'source': 'Pinnacle'}
    lp.live_probable_job(request=request, parse_live=lambda r: (live_odds, []), pre_fetch=lambda fid: pre, now_ts=1000)
    rec = lp._load()['202']['ht2']
    assert rec['odds'] == 9.0 and rec['score'] == [0, 2] and 3 < rec['model'] < 25
    # не фаворит или не −2 — сигнала нет
    other = {'home': 'A', 'away': 'B', 'pre': dict(pre, p_home=0.4)}
    assert not lp.ht2_check(other, 'HT', 45, 0, 2, 0, 0, live_odds, 1000)
    other = {'home': 'A', 'away': 'B', 'pre': pre}
    assert not lp.ht2_check(other, 'HT', 45, 0, 1, 0, 0, live_odds, 1000)
    assert not lp.ht2_check(other, '2H', 60, 0, 2, 0, 0, live_odds, 1000)
    # матч закончился 3:2 -> П1 зашла
    state['fx'] = []
    state['ids'] = [_fixture(202, 'FT', 90, 3, 2)]
    lp.live_probable_job(request=request, parse_live=lambda r: (live_odds, []), now_ts=1300)
    rep = lp.ht2_report(now_ts=1400)
    assert rep['n'] == 1 and rep['hits'] == 1 and rep['roi'] == 800.0
    assert "1/50" in lp.ht2_report_lines(now_ts=1400)[0]


def _best(label='ТМ 2.5', prob=70.0, odds=1.5):
    return {'label': label, 'prob': prob, 'odds': odds, 'edge': 5.0, 'market_prob': 66.0}


def test_live71_rules():
    ok = {'open': True, 'score': [1, 0], 'updated': 970}
    args = ('2H', 74, 1, 0)
    rec = {'home': 'A', 'away': 'B', 'picks': {}}
    assert not lp.live71_check(rec, None, *args, ok, 1000)
    assert not lp.live71_check(rec, _best(), '2H', 70, 1, 0, ok, 1000)
    assert not lp.live71_check(rec, _best(), '2H', 86, 1, 0, ok, 1000)
    assert not lp.live71_check(rec, _best(), *args, dict(ok, open=False), 1000)       # линия закрыта
    assert not lp.live71_check(rec, _best(), *args, dict(ok, score=[0, 0]), 1000)     # кэф от старого счёта
    assert not lp.live71_check({'picks': {'ТМ 2.5': {'period': '2H', 'minute': 60}}}, _best(), *args, ok, 1000)
    assert lp.live71_check(rec, _best(), *args, ok, 1000)
    assert rec['l71']['odds_age'] == 30 and rec['l71']['take_from'] == 1.48
    assert not lp.live71_check(rec, _best('П1'), '2H', 80, 1, 0, ok, 1200)            # одна ставка на матч
    assert lp.live71_check({'picks': {}}, _best(), *args, None, 1000)                 # данных о линии нет
    lp.settle_record(rec, [1, 1])
    assert rec['l71']['result'] == 'won'


def test_feed_state():
    item = {'status': {'stopped': False, 'blocked': True, 'finished': False}, 'update': '2026-12-29T12:00:00+00:00',
            'teams': {'home': {'goals': 2}, 'away': {'goals': 0}}}
    st = lp.feed_state(item)
    assert (st['open'], st['score'], st['updated']) == (False, [2, 0], 1798545600)
    st = lp.feed_state({})
    assert (st['open'], st['score'], st['updated'], st['lines']['markets']) == (True, None, None, 0)
    lines = lp.feed_lines({'odds': [{'name': 'Fulltime Result', 'values': [{'odd': '2', 'suspended': True}, {'odd': '3'}]}]})
    assert lines == {'markets': 1, 'prices': 2, 'suspended': 1, 'names': ['Fulltime Result']}


def test_live71_job_counts_only_new_signals():
    args = (1.4, 1.2, 1, 0, '2H', 75)
    p = _fair('ТМ 2.5', *args)
    live_odds = _odds_for({'ТМ 2.5': round(1.06 / p, 2), 'ТБ 2.5': round(1 / (1 - p) * 0.95, 2)})
    lp._save({'9': {'home': 'Old', 'away': 'X', 'ts': 900, 'ft': [1, 0], 'picks': {
        'П1': {'ts': 900, 'minute': 75, 'period': '2H', 'odds': 1.5, 'prob': 70, 'result': 'won'}}}})
    state = {'fx': [_fixture(303, '2H', 75, 1, 0)], 'ids': []}

    def request(ep, params):
        if ep == '/fixtures':
            return {'response': state['fx' if 'live' in params else 'ids']}
        return {'response': [{'fixture': {'id': 303}, 'odds': [], 'teams': {'home': {'goals': 1}, 'away': {'goals': 0}}}]}

    def run(ts):
        lp.live_probable_job(request=request, parse_live=lambda r: (live_odds, []), now_ts=ts,
                             pre_fetch=lambda fid: {'lh': 1.4, 'la': 1.2, 'source': 'Pinnacle'})
    run(1000)
    assert lp._load()['303']['l71']['label'] == 'ТМ 2.5' and lp.live71_report(now_ts=1100)['pending'] == 1
    state.update(fx=[], ids=[_fixture(303, 'FT', 90, 2, 1)])
    run(1300)
    rep = lp.live71_report(now_ts=1400)
    assert (rep['n'], rep['hits'], rep['roi']) == (1, 0, -100.0)          # старый сигнал не в счёте
    assert "1/150" in lp.live71_report_lines(now_ts=1400)[0]


def test_live71_other_leagues_counted_separately():
    ok = {'open': True, 'score': [1, 0], 'updated': 970}
    main, exp = ({'home': 'A', 'away': 'B', 'ts': 1000, 'picks': {}, **x} for x in ({}, {'exp': 'exp_new'}))
    assert lp.live71_check(main, _best(), '2H', 74, 1, 0, ok, 1000)
    assert lp.live71_check(exp, _best(), '2H', 74, 1, 0, ok, 1000)
    lp.settle_record(main, [1, 0])
    lp.settle_record(exp, [3, 0])
    lp._save({'1': main, '2': exp})
    assert [lp.live71_report(now_ts=1100, exp=e)['hits'] for e in (False, True)] == [1, 0]
    assert [x.split(':')[0] for x in lp.live71_report_lines(now_ts=1100)] == \
        ["Ставки на 71–85'", "Ставки на 71–85', другие лиги"]
    from botcore import strategy_auto
    assert [r['profit'] for k in ('live71', 'live71_exp') for r in strategy_auto.rows_for(k)] == [0.5, -1.0]


@pytest.mark.parametrize('exp,key', [(None, 'live71'), ('exp_new', 'live71_exp')])
def test_live71_result_push_once(monkeypatch, exp, key):
    from botcore import strategy_auto
    sent = []
    monkeypatch.setattr(strategy_auto, 'push', lambda k, t: sent.append((k, t)))
    bet = {'ts': 900, 'minute': 83, 'score': [2, 2], 'label': 'X', 'odds': 1.44, 'prob': 72.0, 'result': None}
    recs = {str(i): {'home': 'A', 'away': 'B', 'ts': 900, 'ft': None, 'picks': {}, 'l71': dict(bet),
                     **({'exp': exp} if exp else {})} for i in (1, 2, 3)}
    lp._save(recs)

    def request(ep, params):
        return {'response': [] if 'ids' not in params else [
            _fixture(1, 'FT', 90, 4, 2), _fixture(2, 'FT', 90, 2, 2), _fixture(3, 'ABD', 84, 2, 2)]}
    for ts in (1000, 1200):
        lp.live_probable_job(request=request, parse_live=lambda r: ({}, []), now_ts=ts)
    assert [k for k, _ in sent] == [key] * 3                              # второй проход ничего не шлёт
    assert sent[0][1].startswith('❌ Не зашла: X @ 1.44\nA – B 4:2 (ставка на 83\' при 2:2)\nВсего зашло 1 из 2')
    assert sent[1][1].startswith('✅ Зашла') and 'не доигран' in sent[2][1]


def test_seen71_explains_missing_bet():
    """Матч есть в лайв-линии, но все кэфы закрыты: ставки нет, причина записана."""
    empty = {'1x2': {}, 'ou': {}, 'btts': {}, 'ou1h': {}}

    def request(ep, params):
        if ep == '/fixtures':
            return {'response': [_fixture(404, '2H', 81, 0, 0)]}
        return {'response': [{'fixture': {'id': 404}, 'odds': [
            {'name': 'Fulltime Result', 'values': [{'value': 'Draw', 'odd': '1.5', 'suspended': True}]}]}]}
    lp.live_probable_job(request=request, parse_live=lambda r: (empty, []), now_ts=1000,
                         pre_fetch=lambda fid: {'lh': 1.0, 'la': 1.3, 'source': 'Pinnacle'})
    s = lp.seen71(404)
    assert s['bet'] is None and s['seen'][0]['feed']['lines']['suspended'] == 1
    assert {o['verdict'] for o in s['seen'][0]['outcomes']} == {'no_price'}
    assert lp.cards_for([404], now_ts=1100)[404]['has_odds'] is False
    assert lp.seen71(1)['seen'] == []
