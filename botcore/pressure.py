# -*- coding: utf-8 -*-
"""
Кто давит в лайв-матче: объёмное поле (последние 10 минут) и «волна» по пятиминуткам.

API-Football отдаёт удары и угловые только суммой с начала матча, поэтому бот сам копит снимки:
задача pressure_job раз в PRESSURE_MINUTES минут берёт статистику всех идущих матчей, плюс снимок
добавляется каждый раз, когда статистику матча и так запросила открытая вкладка «Лайв» (observe).
Разница соседних снимков делится поровну на минуты между ними и складывается в пятиминутки.

Давление команды = удары + удары в створ (ещё раз) + угловые.
Если между снимками больше MAX_GAP минут (бот перезапускался, матч подхвачен не с начала),
эти пятиминутки отдаются как None: данных нет, а не «никто не давил».
"""
import json
import os
import time
from threading import Lock

from botcore.common import DATA_DIR, logger

STEP = 5
MAX_GAP = 9                 # минут матча между снимками, которые ещё можно разнести по пятиминуткам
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
    minute = max(1, min(int(st['elapsed']), end))      # добавленное время относим к последней пятиминутке тайма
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


def _force(d):
    return d[0] + d[1] + d[2], d[3] + d[4] + d[5]


def wave(fid):
    """-> {'step', 'bars': [[хозяева, гости] | None, ...], 'now': {'side', 'share', 'shots', 'corners'} | None};
    None — меньше двух пятиминуток с данными, рисовать нечего."""
    with _lock:
        pts = [list(p) for p in (_load().get(str(fid)) or {}).get('pts') or []]
    if not pts:
        return None
    mins = _by_minute(pts)
    bars = []
    for i in range(0, len(mins), STEP):
        part = mins[i:i + STEP]
        known = [_force(d) for d in part if d]
        bars.append([round(sum(k[s] for k in known), 1) for s in (0, 1)] if len(known) * 2 >= len(part) else None)
    if sum(b is not None for b in bars) < 2:
        return None
    now, last = None, mins[-RECENT:]
    if len(last) == RECENT and all(last):
        s = [sum(d[i] for d in last) for i in range(6)]
        h, a = _force(s)
        side = 'home' if h >= a * 1.3 and h - a >= 1.5 else 'away' if a >= h * 1.3 and a - h >= 1.5 else 'even'
        now = {'side': side, 'share': round(h / (h + a), 2) if h + a else 0.5}
        if side != 'even':
            k = 0 if side == 'home' else 3
            now.update(shots=round(s[k]), corners=round(s[k + 2]))
    return {'step': STEP, 'bars': bars, 'now': now}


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
        logger.info(f"🌊 Волна давления: {n} из {len(ids)} идущих матчей со статистикой")
    return n
