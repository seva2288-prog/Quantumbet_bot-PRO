# -*- coding: utf-8 -*-
"""
Движение линии Pinnacle по матчам и пуш в Telegram при сильном падении кэфа.

Раз в LINE_WATCH_MINUTES минут берём свежую линию лиг приложения (сегодня и завтра по МСК)
и для каждого не начавшегося матча сохраняем точку Pinnacle: П1, Х, П2, ТБ 2.5, ТМ 2.5.
Точка пишется, только если цена изменилась или с прошлой точки прошло 3 часа.

Падение считается от первого замера бота (это не всегда открытие линии у букмекера):
    drop = 1 − сейчас / первый замер
drop ≥ LINE_DROP_ALERT_PCT% -> одно сообщение админу на исход матча.

Запросы к API-Football: 1 /odds на лигу и дату (страница ~10 матчей), список матчей берётся из кэша.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.config import Config
from botcore import market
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
        if not first or not cur or key in alerted:
            continue
        d = (1 - cur / first) * 100
        if d >= threshold:
            out.append((label, key, first, cur, round(d, 1)))
    return out


def alert_text(rec, drops, best=None):
    lines = [f"📉 Линия Pinnacle падает: {rec.get('home')} – {rec.get('away')}",
             f"{rec.get('league', '')}, начало {_msk(rec.get('ts') or 0)} МСК"]
    for label, key, first, cur, d in drops:
        tail = ''
        if best and best.get(key):
            price, book = best[key]
            if price and book and not market._is_sharp(book):
                tail = f"; лучший кэф сейчас {price:.2f} ({book})"
        lines.append(f"{label}: {first:.2f} → {cur:.2f} (−{d:.1f}%){tail}")
    lines.append('Падение от первого замера бота. Деньги идут в эту сторону; кэф, который ещё не упал, — шанс взять цену выше закрытия.')
    return '\n'.join(lines)


def line_watch_job(fixtures=None, fetch_league=None, notify=None, now=None):
    """Снимок линии Pinnacle по лигам приложения + пуш о падениях. -> число новых точек."""
    if not getattr(Config, 'LINE_WATCH_ENABLED', True):
        return 0
    from botcore import app_tools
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
                            'ts': f.get('ts'), 'book': sp[0]})
                if add_point(rec, sp[1], now_ts):
                    added += 1
                drops = check_drops(rec)
                if drops and getattr(Config, 'LINE_ALERTS_ENABLED', True):
                    best = {k: market.best_price(fo, k) for _, k, *_ in drops}
                    notify(alert_text(rec, drops, best))
                    for label, k, first, cur, dp in drops:
                        rec['alerted'][k] = {'at': int(now_ts), 'first': first, 'now': cur, 'drop': dp}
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
                        'at': _msk(a.get('at', 0)), 'at_ts': a.get('at', 0)})
    out.sort(key=lambda x: x['at_ts'], reverse=True)
    return out
