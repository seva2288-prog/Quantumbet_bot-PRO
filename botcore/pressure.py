# -*- coding: utf-8 -*-
"""
«Кто давит» в лайв-карточке: удары, удары в створ и угловые за последние 10 минут.

API-Football отдаёт статистику только суммой с начала матча, поэтому бот сам копит снимки:
задача pressure_job раз в PRESSURE_MINUTES минут берёт статистику всех идущих матчей, плюс снимок
добавляется каждый раз, когда статистику матча и так запросила открытая вкладка «Лайв» (observe).
Разница соседних снимков делится поровну на минуты между ними.

Давит та команда, у которой сумма этих трёх чисел заметно больше. Если между снимками больше MAX_GAP минут
(бот перезапускался, матч подхвачен не с начала), блока на карточке нет, пока не накопятся 10 минут.
"""
import json
import os
import time
from threading import Lock

from botcore.common import DATA_DIR, logger

MAX_GAP = 9                 # минут матча между снимками, которые ещё можно разнести по минутам
KEEP_SECONDS = 12 * 3600
RECENT = 10                 # «сейчас» — последние столько минут
KEYS = ('Total Shots', 'Shots on Goal', 'Corner Kicks')
PERIOD_END = {'1H': 45, 'HT': 45, '2H': 90, 'ET': 120, 'BT': 105}

_data = None                # {fid: {'at': unix, 'pts': [[минута, уд_х, створ_х, угл_х, уд_г, створ_г, угл_г], ...]}}
_dirty = False
_lock = Lock()
_path = None


def set_path(p):
    """Тесты подставляют временный файл."""
    global _path, _data, _dirty
    _path, _data, _dirty = p, None, False


def _file():
    return _path or os.path.join(DATA_DIR, 'live_pressure.json')


def _load():
    global _data
    if _data is None:
        try:
            with open(_file(), encoding='utf-8') as f:
                _data = json.load(f)
        except Exception:
            _data = {}
    return _data


def _totals(fx):
    """Удары / в створ / угловые хозяев и гостей или None, если статистики по матчу нет."""
    hid = ((fx.get('teams') or {}).get('home') or {}).get('id')
    sides = {}
    for block in fx.get('statistics') or []:
        vals = {s.get('type'): s.get('value') for s in block.get('statistics') or []}
        if KEYS[0] not in vals:
            continue
        try:
            row = [int(vals.get(k) or 0) for k in KEYS]
        except (TypeError, ValueError):
            continue
        sides['h' if (block.get('team') or {}).get('id') == hid else 'a'] = row
    return sides['h'] + sides['a'] if len(sides) == 2 else None


def observe(fx, now_ts=None):
    """Запоминает снимок из элемента ответа /fixtures?id(s)=. -> True, если снимок записан."""
    global _dirty
    info = fx.get('fixture') or {}
    st = info.get('status') or {}
    end = PERIOD_END.get(st.get('short'))
    if not end or st.get('elapsed') is None or not info.get('id'):
        return False
    tot = _totals(fx)
    if tot is None:
        return False
    minute = max(1, min(int(st['elapsed']), end))      # добавленное время относим к последней минуте тайма
    with _lock:
        rec = _load().setdefault(str(info['id']), {'pts': []})
        pts = rec['pts']
        if pts and minute < pts[-1][0]:
            return False                               # запоздавший ответ
        if pts:
            tot = [max(a, b) for a, b in zip(tot, pts[-1][1:])]    # API иногда снимает удар и возвращает его обратно
        if pts and pts[-1][0] == minute:
            pts[-1] = [minute, *tot]
        else:
            pts.append([minute, *tot])
        rec['at'] = time.time() if now_ts is None else now_ts
        _dirty = True
    return True


def _by_minute(pts):
    """-> список по минутам: шесть приростов или None, если за эту минуту данных нет."""
    out = [None] * pts[-1][0]
    prev = [0] * 7
    for p in pts:
        n = p[0] - prev[0]
        if 0 < n <= MAX_GAP:
            for m in range(prev[0], p[0]):
                out[m] = [(b - a) / n for a, b in zip(prev[1:], p[1:])]
        prev = p
    return out


def recent(fid):
    """Последние RECENT минут: -> {'side': 'home'|'away'|'even'|'quiet', 'share': доля хозяев 0..1,
    'shots'|'on_target'|'corners': [хозяева, гости]}; None — за эти минуты есть не все данные."""
    with _lock:
        pts = [list(p) for p in (_load().get(str(fid)) or {}).get('pts') or []]
    last = _by_minute(pts)[-RECENT:] if pts else []
    if len(last) < RECENT or not all(last):
        return None
    s = [round(sum(d[i] for d in last)) for i in range(6)]
    h, a = sum(s[:3]), sum(s[3:])
    if h + a < 2:
        side = 'quiet'
    elif abs(h - a) >= 2 and max(h, a) >= 1.3 * min(h, a):
        side = 'home' if h > a else 'away'
    else:
        side = 'even'
    return {'side': side, 'share': round(h / (h + a), 2) if h + a else 0.5,
            'shots': [s[0], s[3]], 'on_target': [s[1], s[4]], 'corners': [s[2], s[5]]}


def _save(now_ts):
    global _dirty
    with _lock:
        d = _load()
        for fid in [k for k, v in d.items() if now_ts - (v.get('at') or 0) > KEEP_SECONDS]:
            d.pop(fid)
            _dirty = True
        if not _dirty:
            return
        tmp = _file() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(d, f, separators=(',', ':'))
        os.replace(tmp, _file())
        _dirty = False


def pressure_job(request=None, now_ts=None):
    """Снимок статистики всех идущих матчей: 1 запрос + по одному на каждые 20 матчей. -> сколько записано."""
    now_ts = time.time() if now_ts is None else now_ts
    if request is None:
        from botcore.football_api import football_api
        request = football_api._make_request
    live = (request('/fixtures', {'live': 'all'}) or {}).get('response') or []
    ids = [str(f['fixture']['id']) for f in live
           if ((f.get('fixture') or {}).get('status') or {}).get('short') in PERIOD_END]
    n = 0
    for i in range(0, len(ids), 20):
        for f in (request('/fixtures', {'ids': '-'.join(ids[i:i + 20])}) or {}).get('response') or []:
            n += observe(f, now_ts)
    _save(now_ts)
    if ids:
        logger.info(f"🌊 Кто давит: {n} из {len(ids)} идущих матчей со статистикой")
    return n
