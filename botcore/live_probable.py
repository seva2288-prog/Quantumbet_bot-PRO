# -*- coding: utf-8 -*-
"""
«Вероятные исходы» в лайве: по счёту, минуте и красным — самые вероятные исходы матча
с честным кэфом и лайв-кэфом, отметка «ставка» и бумажный учёт таких сигналов.

Модель (привязана к рынку, без формы команд):
  • сила команд — предматчевая линия Pinnacle (1X2 + ТБ/ТМ 2.5 -> λ хозяев и гостей, как в
    botcore/probable.derived_probabilities);
  • распределение голов по минутам, влияние счёта и красных подогнаны на 5 184 матчах
    (АПЛ, Ла Лига, Бундеслига, Серия A, Лига 1, Эредивизи, Чемпионшип, 23/24–24/25):
    в 1-м тайме 44.5% голов, в 90+ — 8.2%; отстающий на гол забивает в 1.16 раза чаще,
    ведущий в 0.96; команда в меньшинстве ×0.59, её соперник ×1.54;
  • оставшийся матч считается по минутам с пересчётом счёта (динамика, не один Пуассон).
Проверка на отложенном сезоне 24/25 — ниже у констант.

Лайв-кэфы — одна общая линия API-Football (/odds/live), без разбивки по конторам. У лайв-линий
большая маржа и задержка, поэтому «ставка» строже, чем до матча: p ≥ 60%, перевес 3–15%, нет
красных, не позже 85', и модель не расходится с самой лайв-линией больше чем на 12 п.п.
Сигналы пишутся в бумажный журнал (live_probable.json на диске) и рассчитываются после матча.
"""
import json
import math
import os
import time
from datetime import datetime
from threading import Lock

from app.config import Config
from botcore import market
from botcore.common import DATA_DIR, logger

# ‰ голов матча в минуту по пятиминуткам 1–5, 6–10 … 86–90; 45 и 90 — вместе с добавленным временем
BUCKET = (7.38, 9.17, 9.47, 9.70, 9.67, 9.27, 9.52, 9.26, 9.54,
          9.41, 11.33, 11.62, 11.66, 10.47, 11.06, 10.51, 10.01, 10.63)
M45, M90 = 39.73, 82.06
# множители темпа голов команды: разница в счёте с её стороны, свои/чужие красные
STATE_MULT = {-2: 1.055, -1: 1.161, 0: 0.994, 1: 0.956, 2: 0.928}
RED_OWN = {0: 1.013, 1: 0.592}
RED_OPP = {0: 0.982, 1: 1.544}
MAX_EXTRA = 8                   # больше стольких голов до конца не считаем
SUBSTEPS = 8                    # минуты 45 и 90 (с добавленным) делим на шаги
MAX_SHOW_PROB = 0.93            # выше — честный кэф < 1.07, ставить нечего

# Проверка на отложенном сезоне 24/25 (2 580 матчей, срезы 20', перерыв, 60', 75', 85'):
# исходы с прогнозом 60–70% зашли в 65.4% (прогноз 65.3%), 70–80% — 75.1% (74.9%),
# 80–90% — 85.5% (85.2%), 90%+ — 96.1% (95.7%). Без поправок на счёт и красные — хуже (logloss 0.4698 против 0.4657).

VERDICT_TEXT = {
    'bet': 'Ставка: вероятно и лайв-кэф выше честного',
    'low_price': 'Вероятно, но лайв-кэф ниже честного',
    'low_prob': 'Кэф хороший, но вероятность ниже порога',
    'suspicious': 'Перевес слишком большой: линия знает больше',
    'no_price': 'Нет лайв-кэфа',
    'red': 'Есть удаление: только для справки',
    'late': 'Поздно: после 85\' кэфы слишком нестабильны',
    'disagree': 'Модель расходится с лайв-линией',
}


def minute_share(m):
    """Доля голов матча, приходящаяся на минуту m (1..90)."""
    if m == 45:
        return M45 / 1000
    if m == 90:
        return M90 / 1000
    return BUCKET[min((m - 1) // 5, 17)] / 1000


def remaining_steps(period, elapsed):
    """Минуты (с долей), которые ещё впереди. -> [(minute, weight)], weight — доля минуты."""
    e = int(elapsed or 0)
    if period in ('HT',):
        start = 46
        steps = []
    elif period in ('1H',):
        if e >= 45:
            steps = [(45, 0.5)]
            start = 46
        else:
            steps = [(max(e, 1), 0.5)]
            start = max(e, 1) + 1
    elif period in ('2H',):
        if e >= 90:
            return [(90, 0.5)]
        e = max(e, 46)
        steps = [(e, 0.5)]
        start = e + 1
    elif period in ('NS', None, ''):
        steps, start = [], 1
    else:
        return []
    steps += [(m, 1.0) for m in range(start, 91)]
    return steps


def final_distribution(lh, la, hg, ag, period, elapsed, red_h=0, red_a=0):
    """Распределение итогового счёта основного времени -> {(h, a): p}."""
    dist = {(hg, ag): 1.0}
    rh_own, ra_own = RED_OWN[min(red_h, 1)], RED_OWN[min(red_a, 1)]
    rh_opp, ra_opp = RED_OPP[min(red_a, 1)], RED_OPP[min(red_h, 1)]
    cap_h, cap_a = hg + MAX_EXTRA, ag + MAX_EXTRA
    for minute, weight in remaining_steps(period, elapsed):
        share = minute_share(minute) * weight
        n = SUBSTEPS if minute in (45, 90) else 1
        share /= n
        for _ in range(n):
            new = {}
            for (h, a), p in dist.items():
                d = max(-2, min(2, h - a))
                xh = lh * share * STATE_MULT[d] * rh_own * rh_opp
                xa = la * share * STATE_MULT[-d] * ra_own * ra_opp
                ph = 1 - math.exp(-xh) if h < cap_h else 0.0
                pa = 1 - math.exp(-xa) if a < cap_a else 0.0
                for dh, qh in ((0, 1 - ph), (1, ph)):
                    for da, qa in ((0, 1 - pa), (1, pa)):
                        q = p * qh * qa
                        if q > 1e-12:
                            k = (h + dh, a + da)
                            new[k] = new.get(k, 0.0) + q
            dist = new
    return dist


def outcome_probs(dist, hg, ag):
    """Вероятности исходов матча из распределения итогового счёта.
    -> {label: p}; тоталы — только ещё не решённые линии (текущий тотал + 0.5 … + 3.5)."""
    total = hg + ag
    out = {'П1': 0.0, 'X': 0.0, 'П2': 0.0}
    tot = {}
    btts = 0.0
    for (h, a), p in dist.items():
        out['П1' if h > a else 'П2' if a > h else 'X'] += p
        tot[h + a] = tot.get(h + a, 0.0) + p
        if h > 0 and a > 0:
            btts += p
    out['1X'] = out['П1'] + out['X']
    out['X2'] = out['X'] + out['П2']
    out['12'] = out['П1'] + out['П2']
    for k in range(4):
        line = total + k + 0.5
        over = sum(p for t, p in tot.items() if t > line)
        out[f'ТБ {line:.1f}'] = over
        out[f'ТМ {line:.1f}'] = 1 - over
    if not (hg > 0 and ag > 0):
        out['ОБЗ'] = btts
        out['ОБЗ нет'] = 1 - btts
    return out


# ------------------------------------------------------------
# лайв-кэфы
# ------------------------------------------------------------
def live_price(odds, label):
    """Кэф из лайв-линии (_parse_live_odds) для исхода. -> float или None."""
    odds = odds or {}
    x = odds.get('1x2') or {}
    if label in ('П1', 'X', 'П2'):
        return x.get({'П1': '1', 'X': 'X', 'П2': '2'}[label])
    if label.startswith(('ТБ ', 'ТМ ')):
        line = label.split()[1]
        return ((odds.get('ou') or {}).get(line) or {}).get('over' if label.startswith('ТБ') else 'under')
    if label in ('ОБЗ', 'ОБЗ нет'):
        return (odds.get('btts') or {}).get('yes' if label == 'ОБЗ' else 'no')
    return None


def live_market_probs(odds):
    """Вероятности самой лайв-линии без маржи (для сверки с моделью). -> {label: p}"""
    out = {}
    x = (odds or {}).get('1x2') or {}
    p = market.devig([x.get('1'), x.get('X'), x.get('2')])
    if p:
        out.update({'П1': p[0], 'X': p[1], 'П2': p[2]})
    for line, sides in ((odds or {}).get('ou') or {}).items():
        p = market.devig([sides.get('over'), sides.get('under')])
        if p:
            out[f'ТБ {line}'], out[f'ТМ {line}'] = p
    b = (odds or {}).get('btts') or {}
    p = market.devig([b.get('yes'), b.get('no')])
    if p:
        out['ОБЗ'], out['ОБЗ нет'] = p
    return out


def _cfg(name, default):
    return float(getattr(Config, name, default))


def evaluate(lh, la, hg, ag, period, elapsed, red_h=0, red_a=0, odds=None, top_n=5):
    """Главная функция: -> {'outcomes': [...], 'best': строка-ставка или None}.
    Строка: label, prob (%), fair_odds, odds, edge (%), market_prob (%), verdict, verdict_text."""
    min_prob = _cfg('LIVE_PROBABLE_MIN_PROB', 60) / 100
    min_edge = _cfg('LIVE_PROBABLE_MIN_EDGE', 3) / 100
    max_edge = _cfg('LIVE_PROBABLE_MAX_EDGE', 15) / 100
    max_gap = _cfg('LIVE_PROBABLE_MAX_GAP', 12) / 100
    last_min = _cfg('LIVE_PROBABLE_LAST_MINUTE', 85)
    dist = final_distribution(lh, la, hg, ag, period, elapsed, red_h, red_a)
    probs = outcome_probs(dist, hg, ag)
    mkt = live_market_probs(odds)
    minute = int(elapsed or 0) if period != 'HT' else 45
    rows = []
    for label, p in probs.items():
        if p < 0.02 or p > MAX_SHOW_PROB:   # почти решённые исходы (кэф < 1.07) не показываем
            continue
        o = live_price(odds, label)
        edge = (p * o - 1) if o and o > 1.0 else None
        mp = mkt.get(label)
        if edge is None:
            v = 'no_price'
        elif edge > max_edge:
            v = 'suspicious'
        elif edge < min_edge:
            v = 'low_price'
        elif p < min_prob:
            v = 'low_prob'
        elif red_h or red_a:
            v = 'red'
        elif period == '2H' and minute > last_min:
            v = 'late'
        elif mp is not None and abs(p - mp) > max_gap:
            v = 'disagree'
        else:
            v = 'bet'
        rows.append({'label': label, 'prob': round(p * 100, 1), 'fair_odds': round(1 / p, 2),
                     'odds': round(o, 2) if o else None,
                     'edge': round(edge * 100, 1) if edge is not None else None,
                     'market_prob': round(mp * 100, 1) if mp is not None else None,
                     'verdict': v, 'verdict_text': VERDICT_TEXT[v]})
    rows.sort(key=lambda r: -r['prob'])
    best = max((r for r in rows if r['verdict'] == 'bet'), key=lambda r: r['prob'], default=None)
    top = rows[:max(int(top_n), 1)]
    if best and best not in top:
        top.append(best)
    return {'outcomes': top, 'best': best}


# ------------------------------------------------------------
# предматчевая сила команд
# ------------------------------------------------------------
def lambdas_from_probs(p_home, p_away, p_over25):
    from botcore.probable import derived_probabilities
    d = derived_probabilities(p_home, p_away, p_over25)
    return round(d['lambda_home'], 4), round(d['lambda_away'], 4)


def pre_from_line_watch(fid):
    """Последний замер Pinnacle до начала (botcore/line_watch). -> {'lh','la','source'} или None."""
    from botcore import line_watch
    rec = line_watch._load().get(str(fid))
    if not rec or not rec.get('points'):
        return None
    ko = rec.get('ts') or 0
    pts = [p for p in rec['points'] if not ko or p[0] <= ko] or rec['points'][:1]
    last = pts[-1]
    x = market.devig([last[1], last[2], last[3]])
    ou = market.devig([last[4], last[5]])
    if not x or not ou:
        return None
    lh, la = lambdas_from_probs(x[0], x[2], ou[0])
    return {'lh': lh, 'la': la, 'p_home': round(x[0], 4), 'source': 'Pinnacle'}


def pre_from_odds(fid, request):
    """Предматчевая линия /odds?fixture (Pinnacle без маржи, иначе консенсус). -> dict или None."""
    data = request('/odds', {'fixture': fid})
    books = []
    for item in (data or {}).get('response') or []:
        books.extend(item.get('bookmakers') or [])
    if not books:
        return None
    from botcore.football_api import football_api
    fair = market.fair_probabilities(football_api._extract_best_odds(books))
    if '1x2' not in fair or 'ou25' not in fair:
        return None
    p = fair['1x2']['probs']
    lh, la = lambdas_from_probs(p['home'], p['away'], fair['ou25']['probs']['over25'])
    return {'lh': lh, 'la': la, 'p_home': round(p['home'], 4),
            'source': fair['1x2'].get('source') or 'консенсус'}


# ------------------------------------------------------------
# задача: лайв-оценка + бумажный журнал
# ------------------------------------------------------------
_path = None
_lock = Lock()
KEEP_DAYS = 400            # журнал ставок: редкому «Камбэку» (~1 в неделю) нужно 50 матчей для решения
_FINISHED = ('FT', 'AET', 'PEN')
_DEAD = ('PST', 'CANC', 'ABD', 'AWD', 'WO')
FRESH_S = 8 * 60          # оценка на карточке считается свежей столько секунд
PER_FIXTURE_MAX = 10


def set_path(p):
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'live_probable.json')


def _load():
    try:
        with open(_file(), encoding='utf-8') as fh:
            d = json.load(fh)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d):
    with _lock:
        tmp = _file() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(tmp, _file())


def red_cards(fixture):
    """Красные (включая вторую жёлтую) по командам из events ответа /fixtures. -> (h, a)"""
    hid = ((fixture.get('teams') or {}).get('home') or {}).get('id')
    h = a = 0
    for e in fixture.get('events') or []:
        if e.get('type') == 'Card' and str(e.get('detail')) in ('Red Card', 'Second Yellow card'):
            if (e.get('team') or {}).get('id') == hid:
                h += 1
            else:
                a += 1
    return h, a


def _api():
    from botcore.football_api import football_api
    return football_api._make_request


def _live_odds_map(request, parse_live, feed=None):
    """Все лайв-кэфы одним запросом /odds/live -> {fid: odds}. feed (dict) — сюда же состояние линии."""
    out = {}
    data = request('/odds/live', {})
    for item in (data or {}).get('response') or []:
        fid = str(((item.get('fixture') or {}).get('id')))
        try:
            out[fid] = parse_live({'response': [item]})[0]
            if feed is not None:
                feed[fid] = feed_state(item)
        except Exception:
            continue
    return out


def live_probable_job(request=None, parse_live=None, pre_fetch=None, now_ts=None):
    """Один проход (каждые LIVE_PROBABLE_MINUTES). -> число новых бумажных сигналов."""
    request = request or _api()
    if parse_live is None:
        from botcore.ht_stats import _parse_live_odds as parse_live
    pre_fetch = pre_fetch or (lambda fid: pre_from_line_watch(fid) or pre_from_odds(fid, request))
    now_ts = now_ts if now_ts is not None else time.time()
    from botcore import experiment, strategy_auto
    from botcore.late85 import league_ids
    data = _load()
    new_picks = 0

    live = request('/fixtures', {'live': '-'.join(str(x) for x in sorted({*league_ids(), *experiment.league_ids()}))})
    fixtures = [f for f in (live or {}).get('response') or []
                if ((f.get('fixture') or {}).get('status') or {}).get('short') in ('1H', 'HT', '2H')]
    feed = {}
    odds_map = _live_odds_map(request, parse_live, feed) if fixtures else {}
    if fixtures and not odds_map:
        # общий запрос пустой (ошибка/лимит): по одному матчу, не больше PER_FIXTURE_MAX за проход
        for f in fixtures[:PER_FIXTURE_MAX]:
            fid = str((f.get('fixture') or {}).get('id'))
            try:
                resp = request('/odds/live', {'fixture': fid})
                odds_map[fid] = parse_live(resp)[0]
                feed[fid] = feed_state(((resp or {}).get('response') or [{}])[0])
            except Exception as e:
                logger.debug(f"live_probable odds {fid}: {e}")
    for f in fixtures:
        fx = f.get('fixture') or {}
        fid = str(fx.get('id'))
        st = fx.get('status') or {}
        g = f.get('goals') or {}
        if g.get('home') is None:
            continue
        rec = data.get(fid)
        if rec is None:
            t = f.get('teams') or {}
            rec = data[fid] = {'home': (t.get('home') or {}).get('name'), 'away': (t.get('away') or {}).get('name'),
                               'league': (f.get('league') or {}).get('id'), 'ts': int(now_ts),
                               'pre': None, 'pre_tries': 0, 'picks': {}, 'ft': None}
            if experiment.is_experiment(rec['league']):
                rec['exp'] = experiment.group(rec['league'])   # экспериментальная лига: свой счёт, в общие итоги не входит
        if rec['pre'] is None and rec.get('pre_tries', 0) < 2:
            rec['pre_tries'] = rec.get('pre_tries', 0) + 1
            try:
                rec['pre'] = pre_fetch(fid)
            except Exception as e:
                logger.warning(f"live_probable pre {fid}: {e}")
        if not rec['pre']:
            continue
        hg, ag = int(g['home']), int(g['away'])
        rh, ra = red_cards(f)
        odds = odds_map.get(fid) or {}
        res = evaluate(rec['pre']['lh'], rec['pre']['la'], hg, ag, st.get('short'), st.get('elapsed'), rh, ra, odds)
        rec['last'] = {'ts': int(now_ts), 'period': st.get('short'), 'minute': st.get('elapsed'),
                       'score': [hg, ag], 'red': [rh, ra], 'has_odds': has_prices(odds), 'feed': (feed.get(fid) or {}).get('lines'),
                       'outcomes': res['outcomes'], 'pre_source': rec['pre'].get('source')}
        if st.get('short') == '2H' and LIVE71_FROM <= int(st.get('elapsed') or 0) <= LIVE71_TO:
            # что бот видел на 71–85': чтобы потом ответить, почему ставки не было
            rec.setdefault('seen71', []).append({
                'minute': st.get('elapsed'), 'score': [hg, ag], 'red': [rh, ra], 'feed': feed.get(fid),
                'outcomes': [{k: r[k] for k in ('label', 'prob', 'odds', 'edge', 'verdict')}
                             for r in res['outcomes'] if r['prob'] >= _cfg('LIVE_PROBABLE_MIN_PROB', 60)]})
        try:
            if not rec.get('exp') and ht2_check(rec, st.get('short'), st.get('elapsed'), hg, ag, rh, ra, odds, now_ts):
                new_picks += 1
        except Exception as e:
            logger.warning(f"ht2 {fid}: {e}")
        b = res['best']
        l71 = False
        key = experiment.rec_group(rec) + '_live' if rec.get('exp') else 'live_probable'
        try:
            l71 = live71_check(rec, b, st.get('short'), st.get('elapsed'), hg, ag, feed.get(fid), now_ts)
            new_picks += int(l71)
        except Exception as e:
            logger.warning(f"live71 {fid}: {e}")
        if b and b['label'] not in rec['picks'] and getattr(Config, 'LIVE_PROBABLE_PAPER_ENABLED', True) \
                and strategy_auto.mode(key) != 'off':
            rec['picks'][b['label']] = {'ts': int(now_ts), 'minute': st.get('elapsed'), 'period': st.get('short'),
                                        'score': [hg, ag], 'odds': b['odds'], 'prob': b['prob'], 'edge': b['edge'],
                                        'result': None}
            new_picks += 1
            logger.info(f"🎲 Лайв-исход (бумага): {rec['home']}–{rec['away']} {hg}:{ag} {st.get('elapsed')}' "
                        f"{b['label']} @ {b['odds']} p={b['prob']}% перевес {b['edge']}%")
            if not (l71 and strategy_auto.mode(live71_key(rec)) == 'real'):      # об этом матче уже написали
                strategy_auto.push(key, f"{rec['home']} – {rec['away']} {hg}:{ag} ({st.get('elapsed')}')\n"
                                        f"{b['label']} @ {b['odds']}, вероятность {b['prob']}%, "
                                        f"перевес +{b['edge']}%")

    # итог: матчи, которые закончились или пропали из live
    live_ids = {str((f.get('fixture') or {}).get('id')) for f in fixtures}
    pend = [fid for fid, r in data.items() if (r.get('picks') or r.get('ht2') or r.get('l71'))
            and r.get('ft') is None and fid not in live_ids][:20]
    ended = []                               # матчи со ставкой 71–85', по которым сейчас появился итог
    if pend:
        resp = request('/fixtures', {'ids': '-'.join(pend)})
        for f in (resp or {}).get('response') or []:
            fid = str((f.get('fixture') or {}).get('id'))
            short = ((f.get('fixture') or {}).get('status') or {}).get('short')
            g = f.get('goals') or {}
            if fid not in data:
                continue
            if short in _FINISHED and g.get('home') is not None:
                ft = [int(g['home']), int(g['away'])]
                # основное время: при AET/PEN берём счёт после 90 минут
                ftb = (f.get('score') or {}).get('fulltime') or {}
                if short != 'FT' and ftb.get('home') is not None:
                    ft = [int(ftb['home']), int(ftb['away'])]
                settle_record(data[fid], ft)
            elif short in _DEAD:
                data[fid]['ft'] = 'void'
            if data[fid].get('l71') and data[fid].get('ft') is not None:
                ended.append(data[fid])
    cutoff = now_ts - KEEP_DAYS * 86400
    for fid in [k for k, r in data.items() if (r.get('ts') or 0) < cutoff
                or (not r.get('picks') and not r.get('ht2') and not r.get('l71') and (r.get('ts') or 0) < now_ts - 86400)]:
        del data[fid]
    for r in data.values():                  # снимок лайва старых матчей не нужен, остаётся только ставка
        if (r.get('ts') or 0) < now_ts - 2 * 86400:
            r.pop('last', None)
            r.pop('seen71', None)
    _save(data)
    for rec in ended:                        # после записи на диск: перезапуск не пришлёт итог второй раз
        try:
            strategy_auto.push(live71_key(rec), live71_result_text(rec, now_ts))
        except Exception as e:
            logger.warning(f"live71 result: {e}")
    return new_picks


def settle_record(rec, ft):
    from botcore.live_extras import bet_status
    rec['ft'] = ft
    for label, pk in (rec.get('picks') or {}).items():
        st = bet_status(label, ft[0], ft[1], is_final=True)
        pk['result'] = (st or {}).get('state')
    if rec.get('ht2'):
        rec['ht2']['result'] = 'won' if ft[0] > ft[1] else 'lost'
    if rec.get('l71'):
        st = bet_status(rec['l71']['label'], ft[0], ft[1], is_final=True)
        rec['l71']['result'] = (st or {}).get('state')


def cards_for(fids, now_ts=None):
    now_ts = now_ts if now_ts is not None else time.time()
    data = _load()
    out = {}
    for fid in fids:
        rec = data.get(str(fid))
        if rec and rec.get('last') and now_ts - rec['last']['ts'] <= FRESH_S:
            b = dict(rec['last'])
            b['paper'] = [{'label': k, **v} for k, v in (rec.get('picks') or {}).items()]
            out[fid] = b
    return out


def paper_report(days=30, now_ts=None, exp=None):
    """Итоги бумажных лайв-сигналов: сколько, проходимость против ожидаемой, ROI.
    exp='exp_dz2' / 'exp_new' — только эта группа экспериментальных лиг, None — только обычные."""
    from botcore import experiment
    now_ts = now_ts if now_ts is not None else time.time()
    since = now_ts - days * 86400
    rows = []
    for fid, rec in _load().items():
        if experiment.rec_group(rec) != exp:
            continue
        for label, pk in (rec.get('picks') or {}).items():
            if pk.get('ts', 0) >= since:
                rows.append({'fixture_id': fid, 'home': rec.get('home'), 'away': rec.get('away'),
                             'label': label, **pk})
    done = [r for r in rows if r.get('result') in ('won', 'lost')]
    n = len(done)
    hits = sum(1 for r in done if r['result'] == 'won')
    pnl = sum((r['odds'] - 1) if r['result'] == 'won' else -1 for r in done)

    def grp(pred):
        g = [r for r in done if pred(r)]
        if not g:
            return None
        w = sum(1 for r in g if r['result'] == 'won')
        return {'n': len(g), 'hit_rate': round(w / len(g) * 100, 1),
                'expected': round(sum(r['prob'] for r in g) / len(g), 1),
                'roi': round(sum((r['odds'] - 1) if r['result'] == 'won' else -1 for r in g) / len(g) * 100, 1)}
    rows.sort(key=lambda r: -r.get('ts', 0))
    return {
        'days': days, 'n': n, 'pending': len(rows) - n, 'hits': hits,
        'hit_rate': round(hits / n * 100, 1) if n else None,
        'expected_hit_rate': round(sum(r['prob'] for r in done) / n, 1) if n else None,
        'avg_odds': round(sum(r['odds'] for r in done) / n, 2) if n else None,
        'roi': round(pnl / n * 100, 1) if n else None,
        'by_time': {'1-й тайм': grp(lambda r: r.get('period') == '1H'),
                    'перерыв–70\'': grp(lambda r: r.get('period') in ('HT', '2H') and (r.get('minute') or 0) <= 70),
                    '71–85\'': grp(lambda r: r.get('period') == '2H' and (r.get('minute') or 0) > 70)},
        'target': 100, 'recent': rows[:30],
    }


# ------------------------------------------------------------
# Бумага «71–85'»: отдельный счёт лайв-сигналов конца матча
# ------------------------------------------------------------
# Отрезок выбран ПОСЛЕ просмотра журнала (29.12.2026: 55 сигналов, прошло 87.3% при ожидаемых 71.1%, ROI +31.2%),
# поэтому те сигналы в счёт не идут: здесь только новые, с момента запуска счёта.
# Правило то же, что у общего журнала, плюс два условия, чтобы ставка была настоящей:
#   • одна ставка на матч — первый сигнал на 71–85' (две ставки на матч — одно наблюдение);
#   • линия живая: не закрыта и считает тот же счёт, что и матч (иначе кэф остался от старого счёта).
# Решение на 150 матчах принимает strategy_auto (ROI ≥ +3% и t ≥ 2.5) — тогда включаются сообщения в Telegram.
LIVE71_TARGET = 150
LIVE71_FROM, LIVE71_TO = 71, 85
# Экспериментальные лиги (botcore/experiment.py) — такой же, но отдельный счёт live71_exp.
LIVE71_BEFORE = {'n': 55, 'hit_rate': 87.3, 'expected': 71.1, 'roi': 31.2}


def has_prices(odds):
    """Есть ли в разобранной линии хоть один кэф (матч бывает в ответе и с пустой линией)."""
    odds = odds or {}
    return bool(odds.get('1x2') or odds.get('ou') or odds.get('btts'))


def feed_lines(item):
    """Сколько рынков и кэфов прислал API и сколько закрыто: {'markets', 'prices', 'suspended', 'names'}."""
    bets = item.get('odds')
    if not isinstance(bets, list):
        bets = [b for bk in item.get('bookmakers') or [] for b in bk.get('bets') or []]
    vals = [v for b in bets for v in b.get('values') or []]
    return {'markets': len(bets), 'prices': len(vals), 'suspended': sum(1 for v in vals if v.get('suspended')),
            'names': sorted({str(b.get('name')) for b in bets})[:15]}


def feed_state(item):
    """Состояние лайв-линии из ответа /odds/live: {'open', 'score', 'updated', 'lines'}; чего нет — None."""
    st = item.get('status') or {}
    t = item.get('teams') or {}
    hg, ag = (t.get('home') or {}).get('goals'), (t.get('away') or {}).get('goals')
    try:
        upd = int(datetime.fromisoformat(str(item.get('update')).replace('Z', '+00:00')).timestamp())
    except ValueError:
        upd = None
    return {'open': not any(st.get(k) for k in ('stopped', 'blocked', 'finished')),
            'score': [int(hg), int(ag)] if hg is not None and ag is not None else None, 'updated': upd,
            'lines': feed_lines(item)}


def live71_key(rec):
    """Стратегия счёта «71–85'» для матча: обычные лиги или экспериментальные."""
    return 'live71_exp' if rec.get('exp') else 'live71'


def live71_check(rec, best, period, elapsed, hg, ag, feed, now_ts):
    """Записать первый сигнал матча на 71–85'. -> True, если записан."""
    from botcore import strategy_auto
    key = live71_key(rec)
    minute = int(elapsed or 0)
    if not best or rec.get('l71') or period != '2H' or not LIVE71_FROM <= minute <= LIVE71_TO \
            or not getattr(Config, 'LIVE71_PAPER_ENABLED', True) or strategy_auto.mode(key) == 'off':
        return False
    # исход, который бот нашёл ещё до 71-й минуты, в исходную выборку не попадал: новым не считаем
    old = (rec.get('picks') or {}).get(best['label'])
    if old and not (old.get('period') == '2H' and (old.get('minute') or 0) >= LIVE71_FROM):
        return False
    feed = feed or {}
    if feed.get('open') is False or (feed.get('score') and feed['score'] != [hg, ag]):
        return False
    upd = feed.get('updated')
    take_from = math.ceil((1 + _cfg('LIVE_PROBABLE_MIN_EDGE', 3) / 100) / (best['prob'] / 100) * 100 - 1e-9) / 100
    rec['l71'] = {'ts': int(now_ts), 'minute': minute, 'score': [hg, ag], 'label': best['label'],
                  'odds': best['odds'], 'take_from': take_from, 'prob': best['prob'], 'edge': best['edge'],
                  'market_prob': best.get('market_prob'),
                  'odds_age': max(0, int(now_ts) - upd) if upd else None, 'result': None}
    logger.info(f"⏱ 71–85' (бумага): {rec.get('home')}–{rec.get('away')} {hg}:{ag} {minute}' "
                f"{best['label']} @ {best['odds']} p={best['prob']}%")
    strategy_auto.push(key, f"{rec.get('home')} – {rec.get('away')} {hg}:{ag} ({minute}')\n"
                            f"{best['label']}, брать от {take_from:.2f} (сейчас {best['odds']})")
    return True


def seen71(fid):
    """Что бот видел в матче на 71–85': минута, счёт, состояние линии, исходы от порога вероятности."""
    rec = _load().get(str(fid)) or {}
    return {'home': rec.get('home'), 'away': rec.get('away'), 'pre': rec.get('pre'), 'bet': rec.get('l71'),
            'seen': rec.get('seen71') or []}


def live71_result_text(rec, now_ts=None):
    """Итог ставки 71–85' для Telegram: зашла или нет и общий счёт."""
    p, ft = rec['l71'], rec.get('ft')
    bet = f"{p['label']} @ {p['odds']}"
    if p.get('result') not in ('won', 'lost'):
        return f"↩️ {rec.get('home')} – {rec.get('away')}: матч не доигран\n{bet}, не считаем"
    r = live71_report(now_ts=now_ts, exp=bool(rec.get('exp')))
    return (f"{'✅ Зашла' if p['result'] == 'won' else '❌ Не зашла'}: {bet}\n"
            f"{rec.get('home')} – {rec.get('away')} {ft[0]}:{ft[1]} (ставка на {p['minute']}' при {p['score'][0]}:{p['score'][1]})\n"
            f"Всего зашло {r['hits']} из {r['n']}, доходность {r['roi']:+.1f}%")


def live71_report(days=365, now_ts=None, exp=False):
    """Счёт «71–85'»: только новые матчи, по одной ставке на матч. exp=True — экспериментальные лиги."""
    now_ts = now_ts if now_ts is not None else time.time()
    since = now_ts - days * 86400
    rows = [{'fixture_id': fid, 'home': r.get('home'), 'away': r.get('away'), 'void': r.get('ft') == 'void', **r['l71']}
            for fid, r in _load().items() if r.get('l71') and bool(r.get('exp')) == exp and r['l71'].get('ts', 0) >= since]
    done = [r for r in rows if r.get('result') in ('won', 'lost')]
    n = len(done)
    hits = sum(1 for r in done if r['result'] == 'won')
    pnl = sum((r['odds'] - 1) if r['result'] == 'won' else -1 for r in done)
    ages = sorted(r['odds_age'] for r in rows if r.get('odds_age') is not None)
    rows.sort(key=lambda r: -r.get('ts', 0))
    return {
        'days': days, 'n': n, 'pending': sum(1 for r in rows if not r.get('result') and not r['void']), 'hits': hits,
        'hit_rate': round(hits / n * 100, 1) if n else None,
        'expected_hit_rate': round(sum(r['prob'] for r in done) / n, 1) if n else None,
        'breakeven': round(sum(1 / r['odds'] for r in done) / n * 100, 1) if n else None,
        'avg_odds': round(sum(r['odds'] for r in done) / n, 2) if n else None,
        'profit': round(pnl, 2), 'roi': round(pnl / n * 100, 1) if n else None,
        'odds_age_median': ages[len(ages) // 2] if ages else None,
        'before': None if exp else LIVE71_BEFORE, 'target': LIVE71_TARGET, 'recent': rows[:30],
    }


def live71_report_lines(now_ts=None):
    lines = []
    for exp, name in ((False, "Ставки на 71–85'"), (True, "Ставки на 71–85', другие лиги")):
        r = live71_report(now_ts=now_ts, exp=exp)
        if not r['n'] and not r['pending']:
            continue
        line = f"{name}: {r['n']}/{r['target']}"
        if r['n']:
            line += (f", прошло {r['hit_rate']}% (для нуля нужно {r['breakeven']}%), "
                     f"ROI {r['roi']:+.1f}%, средний кэф {r['avg_odds']}")
        if r['pending']:
            line += f", ждут итога {r['pending']}"
        lines.append(line)
    return lines


# ------------------------------------------------------------
# Бумага «Камбэк фаворита»: хозяин-фаворит проигрывает 2 мяча к перерыву -> П1
# ------------------------------------------------------------
# Идея из тенниса («фаворит проиграл первый сет»). Бэктест (project files backtest/other_sports,
# 20 лиг, 19/20–25/26): хозяин с вероятностью победы ≥55% по Pinnacle, в перерыве −2 —
# побеждает в 14.1% против 9.9% по модели со счётом (n=206, оба периода одинаково).
# Безубыток при кэфе ≥7.1. Реальных лайв-кэфов в истории нет, поэтому только бумага:
# пишем лайв-кэф П1 в перерыве и проверяем проходимость и ROI.
HT2_TARGET = 50


def _p_home(pre):
    if pre.get('p_home') is not None:
        return float(pre['p_home'])
    dist = final_distribution(pre['lh'], pre['la'], 0, 0, 'NS', 0)
    return outcome_probs(dist, 0, 0)['П1']


def ht2_check(rec, period, elapsed, hg, ag, red_h, red_a, odds, now_ts):
    """Записать сигнал, если хозяин-фаворит в перерыве проигрывает ровно 2 мяча. -> True, если записан."""
    from botcore import strategy_auto
    if not getattr(Config, 'HT2_PAPER_ENABLED', True) or rec.get('ht2') or not rec.get('pre') \
            or strategy_auto.mode('ht2') == 'off':
        return False
    if not (period == 'HT' or (period == '2H' and int(elapsed or 0) <= 47)):
        return False
    if ag - hg != 2:
        return False
    p_home = _p_home(rec['pre'])
    if p_home * 100 < _cfg('HT2_FAV_MIN', 55):
        return False
    model = outcome_probs(final_distribution(rec['pre']['lh'], rec['pre']['la'], hg, ag, period, elapsed,
                                             red_h, red_a), hg, ag)['П1']
    price = live_price(odds, 'П1')
    rec['ht2'] = {'ts': int(now_ts), 'period': period, 'minute': elapsed, 'score': [hg, ag], 'red': [red_h, red_a],
                  'p_home_pre': round(p_home * 100, 1), 'model': round(model * 100, 1),
                  'odds': float(price) if price else None, 'result': None}
    logger.info(f"📝 Камбэк фаворита (бумага): {rec.get('home')}–{rec.get('away')} {hg}:{ag} перерыв, "
                f"до матча П1 {p_home * 100:.0f}%, модель {model * 100:.1f}%, лайв-кэф {price or '—'}")
    if price:
        strategy_auto.push('ht2', f"{rec.get('home')} – {rec.get('away')} {hg}:{ag}, перерыв\nП1 @ {price}")
    return True


def ht2_report(days=365, now_ts=None):
    """Итоги бумаги «Камбэк фаворита»: проходимость против модели и бэктеста, ROI по записанным кэфам."""
    now_ts = now_ts if now_ts is not None else time.time()
    since = now_ts - days * 86400
    rows = [{'fixture_id': fid, 'home': r.get('home'), 'away': r.get('away'), **r['ht2']}
            for fid, r in _load().items() if r.get('ht2') and r['ht2'].get('ts', 0) >= since]
    done = [r for r in rows if r.get('result') in ('won', 'lost')]
    n = len(done)
    hits = sum(1 for r in done if r['result'] == 'won')
    priced = [r for r in done if r.get('odds')]
    pnl = sum((r['odds'] - 1) if r['result'] == 'won' else -1 for r in priced)
    rows.sort(key=lambda r: -r.get('ts', 0))
    return {
        'days': days, 'n': n, 'pending': len(rows) - n, 'hits': hits,
        'hit_rate': round(hits / n * 100, 1) if n else None,
        'model_hit_rate': round(sum(r['model'] for r in done) / n, 1) if n else None,
        'backtest': {'hit_rate': 14.1, 'model': 9.9, 'breakeven_odds': 7.1},
        'n_priced': len(priced),
        'avg_odds': round(sum(r['odds'] for r in priced) / len(priced), 2) if priced else None,
        'roi': round(pnl / len(priced) * 100, 1) if priced else None,
        'target': HT2_TARGET, 'recent': rows[:30],
    }


def ht2_report_lines(now_ts=None):
    r = ht2_report(now_ts=now_ts)
    if not r['n'] and not r['pending']:
        return []
    line = (f"Камбэк фаворита (хозяин −2 в перерыве → П1): {r['n']}/{r['target']}, "
            f"прошло {r['hit_rate'] if r['hit_rate'] is not None else '—'}% "
            f"(модель {r['model_hit_rate'] if r['model_hit_rate'] is not None else '—'}%, бэктест 14.1%)")
    if r['n_priced']:
        line += f", ROI {r['roi']:+.1f}% по {r['n_priced']} кэфам (средний {r['avg_odds']})"
    if r['pending']:
        line += f", ждут итога {r['pending']}"
    return [line]
