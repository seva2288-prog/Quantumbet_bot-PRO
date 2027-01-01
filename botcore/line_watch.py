# -*- coding: utf-8 -*-
"""
Движение линии Pinnacle по матчам и пуш в Telegram при сильном падении кэфа.

Раз в LINE_WATCH_MINUTES минут берём свежую линию лиг приложения (сегодня и завтра по МСК)
и для каждого не начавшегося матча сохраняем точку Pinnacle: П1, Х, П2, ТБ 2.5, ТМ 2.5.
Точка пишется, только если цена изменилась или с прошлой точки прошло 3 часа.

Падение считается от первого замера бота (это не всегда открытие линии у букмекера):
    drop = 1 − сейчас / первый замер
drop ≥ LINE_DROP_ALERT_PCT% -> падение попадает в список приложения.
Пуш админу — только если на этот исход есть кэф с перевесом над честной ценой Pinnacle
по ТЕКУЩЕЙ линии: edge = p_fair × кэф − 1, LINE_ALERT_MIN_EDGE% ≤ edge ≤ MARKET_MAX_EDGE%.
Без перевеса падение бесполезно: остальные конторы уже подтянулись. Пока до матча есть время,
падение проверяется заново на каждом снимке; пуш — не больше одного на исход.

Запросы к API-Football: 1 /odds на лигу и дату (страница ~10 матчей), список матчей берётся из кэша.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.config import Config
from botcore import market, odds_age
from botcore.common import DATA_DIR, logger

FILE = 'line_history.json'
KEEP_AFTER_KO_H = 24            # история матча хранится сутки после начала
REFRESH_POINT_S = 3 * 3600      # без изменений точка пишется не чаще раза в 3 часа
SELECTIONS = (('П1', 'home'), ('Х', 'draw'), ('П2', 'away'), ('ТБ 2.5', 'over25'), ('ТМ 2.5', 'under25'))

_lock = Lock()
_path = None


def set_path(p):
    """Тесты подставляют временный файл."""
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, FILE)


def _load():
    try:
        with open(_file(), encoding='utf-8') as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d, now_ts):
    d = {k: v for k, v in d.items() if (v.get('ts') or 0) + KEEP_AFTER_KO_H * 3600 >= now_ts}
    tmp = _file() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, _file())


def drop_pct():
    return float(getattr(Config, 'LINE_DROP_ALERT_PCT', 10.0))


def sharp_prices(odds_data):
    """Цены Pinnacle из линии матча -> {'home': 2.1, ...} или None."""
    for name, bm in ((odds_data or {}).get('all_bookmakers') or {}).items():
        if market._is_sharp(name):
            prices = {k: round(float(bm.get(k) or 0), 3) for _, k in SELECTIONS}
            if any(v > 1.0 for v in prices.values()):
                return name, prices
    return None


def _msk(ts):
    return (datetime(1970, 1, 1) + timedelta(seconds=ts + 3 * 3600)).strftime('%d.%m %H:%M')


def add_point(rec, prices, now_ts):
    """Добавляет точку, если цена изменилась или давно не писали. -> True, если добавлена."""
    pts = rec.setdefault('points', [])
    row = [int(now_ts)] + [prices.get(k) or None for _, k in SELECTIONS]
    if pts:
        last = pts[-1]
        if last[1:] == row[1:] and now_ts - last[0] < REFRESH_POINT_S:
            return False
    pts.append(row)
    return True


def min_edge():
    return float(getattr(Config, 'LINE_ALERT_MIN_EDGE', 2.0))


def check_drops(rec, threshold=None):
    """Исходы, где кэф упал от первого замера на threshold% и больше и пуш ещё не отправлен.
    -> [(label, key, first, now, drop_pct)]"""
    threshold = drop_pct() if threshold is None else threshold
    pts = rec.get('points') or []
    if len(pts) < 2:
        return []
    alerted = rec.setdefault('alerted', {})
    out = []
    for i, (label, key) in enumerate(SELECTIONS, start=1):
        first = next((p[i] for p in pts if p[i]), None)
        cur = pts[-1][i]
        # записи до этой версии без поля pushed: пуш по ним уже был
        if not first or not cur or (key in alerted and alerted[key].get('pushed', True)):
            continue
        d = (1 - cur / first) * 100
        if d >= threshold:
            out.append((label, key, first, cur, round(d, 1)))
    return out


# исход линии -> рынок и ключ для честной вероятности
_FAIR = {'home': ('1x2', 'home'), 'draw': ('1x2', 'draw'), 'away': ('1x2', 'away'),
         'over25': ('ou25', 'over25'), 'under25': ('ou25', 'under25')}


def value_offer(odds_data, key, edge_min=None):
    """Лучший кэф не у Pinnacle с перевесом над честной ценой Pinnacle по текущей линии.
    -> {'book', 'odds', 'fair_odds', 'edge'} или None."""
    edge_min = min_edge() if edge_min is None else edge_min
    mkt, out = _FAIR[key]
    fair = market.fair_probabilities(odds_data).get(mkt)
    if not fair or not market._is_sharp(fair['source']):
        return None
    p = fair['probs'][out]
    max_edge = float(getattr(Config, 'MARKET_MAX_EDGE', market.MAX_EDGE * 100))
    best = None
    for name, bm in ((odds_data or {}).get('all_bookmakers') or {}).items():
        o = float((bm or {}).get(key) or 0)
        if o <= 1.0 or market._is_sharp(name):
            continue
        e = (p * o - 1) * 100
        if edge_min <= e <= max_edge and (best is None or o > best['odds']):
            best = {'book': name, 'odds': round(o, 2), 'fair_odds': round(1 / p, 2), 'edge': round(e, 1)}
    return best


def alert_text(rec, drops, offers):
    lines = [f"📉 Линия Pinnacle падает: {rec.get('home')} – {rec.get('away')}",
             f"{rec.get('league', '')}, начало {_msk(rec.get('ts') or 0)} МСК"]
    for label, key, first, cur, d in drops:
        o = offers[key]
        lines.append(f"{label}: Pinnacle {first:.2f} → {cur:.2f} (−{d:.1f}%)")
        lines.append(f"✅ {o['book']} даёт {o['odds']:.2f}, честный кэф {o['fair_odds']:.2f}, перевес +{o['edge']:.1f}%")
    lines.append('Контора ещё не подтянулась за Pinnacle. Кэф может упасть в любую минуту: проверьте перед ставкой.')
    return '\n'.join(lines)


LATE_SOURCE = 'paper_late_value'


def late_pick(odds_data, rec, kick_ts, now_ts, record=None):
    """Поздний скан: за LATE_SCAN_HOURS ч до начала — лучшая ставка с перевесом над честной ценой
    Pinnacle (market.pick_best_bet) в бумагу paper_late_value. Одна запись на матч.
    -> строка ставки или None."""
    if not getattr(Config, 'LATE_SCAN_ENABLED', True) or rec.get('late') or odds_age.is_stale(
            odds_data, datetime.fromtimestamp(now_ts, timezone.utc)):
        return None
    left = (kick_ts or 0) - now_ts
    if not (0 < left <= float(getattr(Config, 'LATE_SCAN_HOURS', 3)) * 3600):
        return None
    row = market.pick_best_bet(odds_data,
                               min_edge=float(getattr(Config, 'LATE_SCAN_MIN_EDGE', 2)) / 100,
                               max_edge=float(getattr(Config, 'MARKET_MAX_EDGE', market.MAX_EDGE * 100)) / 100)
    if not row or not market._is_sharp(row.get('prob_source')) or market._is_sharp(row.get('bookmaker')):
        return None
    if record is None:
        from botcore import strategy_auto
        record = strategy_auto.submit
    match = {'fixture_id': rec.get('fid'), 'home': rec.get('home'), 'away': rec.get('away'),
             'league': rec.get('league'), 'league_id': rec.get('league_id'),
             'match_time': (datetime(1970, 1, 1) + timedelta(seconds=kick_ts + 3 * 3600)).strftime('%d.%m.%Y %H:%M')}
    if record(match, source=LATE_SOURCE, best_bet=row):
        rec['late'] = {'at': int(now_ts), 'label': row['label'], 'odds': row['odds'],
                       'book': row['bookmaker'], 'edge': row['edge']}
        logger.info(f"📝 Поздний скан: {rec.get('home')} – {rec.get('away')} {row['label']} @ {row['odds']} "
                    f"({row['bookmaker']}, перевес {row['edge']:+.1f}%)")
        return row
    return None


def line_watch_job(fixtures=None, fetch_league=None, notify=None, now=None):
    """Снимок линии Pinnacle по лигам приложения + пуш о падениях. -> число новых точек."""
    if not getattr(Config, 'LINE_WATCH_ENABLED', True):
        return 0
    from botcore import app_tools, experiment, fav_over
    if fixtures is None:
        fixtures = app_tools.upcoming_fixtures()
    if fetch_league is None:
        from botcore.football_api import football_api
        fetch_league = football_api.get_odds_fresh_for_league
    notify = notify or app_tools.notify_admin_plain
    now_ts = now if now is not None else time.time()
    groups = {}
    for f in fixtures or []:
        if (f.get('ts') or 0) <= now_ts or not f.get('league_id'):
            continue
        d = datetime.fromtimestamp(f['ts'], timezone.utc).strftime('%Y-%m-%d')
        groups.setdefault((f['league_id'], d), []).append(f)
    added = 0
    with _lock:
        state = _load()
        for (lid, d), items in groups.items():
            try:
                odds_map = fetch_league(lid, d) or {}
            except Exception as e:
                logger.warning(f"line_watch {lid} {d}: {e}")
                continue
            for f in items:
                fo = odds_map.get(f['fixture_id'])
                sp = sharp_prices(fo)
                if not sp:
                    continue
                key = str(f['fixture_id'])
                rec = state.setdefault(key, {})
                rec.update({'home': f.get('home'), 'away': f.get('away'), 'league': f.get('league'),
                            'league_id': lid, 'ts': f.get('ts'), 'book': sp[0], 'fid': f['fixture_id']})
                if add_point(rec, sp[1], now_ts):
                    added += 1
                try:
                    if not experiment.is_experiment(lid):      # счёт позднего скана — только по своим лигам
                        late_pick(fo, rec, f.get('ts'), now_ts)
                except Exception as e:
                    logger.error(f"late_pick {key}: {e}")
                try:
                    fav_over.check(rec, fo, now_ts)
                except Exception as e:
                    logger.error(f"fav_over {key}: {e}")
                drops = check_drops(rec)
                if not drops:
                    continue
                # по старой линии не пушим: кэф конторы мог уже упасть, проверим на следующем обновлении
                stale = odds_age.is_stale(fo, datetime.fromtimestamp(now_ts, timezone.utc))
                offers = {k: None if stale else value_offer(fo, k) for _, k, *_ in drops}
                push = [x for x in drops if offers.get(x[1])]
                alerts = getattr(Config, 'LINE_ALERTS_ENABLED', True) and experiment.group(lid) != 'exp_new'
                if push and alerts:
                    notify(alert_text(rec, push, offers))
                for label, k, first, cur, dp in drops:
                    prev = rec['alerted'].get(k) or {}
                    o = offers.get(k)
                    rec['alerted'][k] = {'at': prev.get('at') or int(now_ts), 'first': first, 'now': cur, 'drop': dp,
                                         'pushed': bool(o) and alerts,
                                         'offer': o or prev.get('offer')}
        _save(state, now_ts)
    if added:
        logger.info(f"📉 Линия Pinnacle: новых точек {added}")
    return added


def history(fixture_id):
    """Ряд точек для графика: {'available', 'labels': [...], 'series': {П1: [...]}, ...}."""
    rec = _load().get(str(fixture_id))
    if not rec or not rec.get('points'):
        return {'available': False}
    pts = rec['points']
    series = {}
    for i, (label, _) in enumerate(SELECTIONS, start=1):
        vals = [p[i] for p in pts]
        if any(vals):
            first = next(v for v in vals if v)
            series[label] = {'values': vals, 'first': first, 'last': next(v for v in reversed(vals) if v),
                             'change_pct': round((next(v for v in reversed(vals) if v) / first - 1) * 100, 1)}
    return {'available': True, 'home': rec.get('home'), 'away': rec.get('away'), 'league': rec.get('league'),
            'kickoff': _msk(rec.get('ts') or 0), 'book': rec.get('book'),
            'times': [p[0] for p in pts], 'labels': [_msk(p[0]) for p in pts], 'series': series,
            'alerted': rec.get('alerted') or {}, 'threshold': drop_pct()}


def sparks():
    """Короткие ряды для мини-графиков в карточках: {fixture_id: {'П1': [кэфы], ..., 'first_at', 'last_at'}}.
    Только матчи, где у исхода хотя бы две точки."""
    out = {}
    for fid, rec in _load().items():
        pts = rec.get('points') or []
        if len(pts) < 2:
            continue
        row = {}
        for i, (label, _) in enumerate(SELECTIONS, start=1):
            vals = [p[i] for p in pts if len(p) > i and p[i]]
            if len(vals) >= 2:
                row[label] = vals
        if row:
            row['first_at'] = _msk(pts[0][0])
            row['last_at'] = _msk(pts[-1][0])
            out[fid] = row
    return out


def recent_alerts(days=2, now=None):
    now_ts = now if now is not None else time.time()
    since = now_ts - days * 86400
    out = []
    for fid, rec in _load().items():
        for key, a in (rec.get('alerted') or {}).items():
            if a.get('at', 0) < since:
                continue
            label = next((lb for lb, k in SELECTIONS if k == key), key)
            out.append({'fixture_id': int(fid), 'home': rec.get('home'), 'away': rec.get('away'),
                        'league': rec.get('league'), 'kickoff': _msk(rec.get('ts') or 0), 'selection': label,
                        'first': a.get('first'), 'now': a.get('now'), 'drop': a.get('drop'),
                        'at': _msk(a.get('at', 0)), 'at_ts': a.get('at', 0),
                        'pushed': bool(a.get('pushed', True)), 'offer': a.get('offer')})
    out.sort(key=lambda x: x['at_ts'], reverse=True)
    return out
