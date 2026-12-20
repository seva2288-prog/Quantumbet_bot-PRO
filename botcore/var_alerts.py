# -*- coding: utf-8 -*-
"""
Пуш в Telegram, когда в лайве отменили гол (VAR).

Зачем: букмекеры иногда не откатывают счёт после отмены гола по VAR и какое-то время
держат линию по «старому» счёту (пример: Dundee Utd — Kilmarnock, 16', БК держала 1:0
вместо 0:0). Чем раньше узнать об отмене, тем больше шансов успеть проверить лайв в БК.

Что делает задача (каждые VAR_ALERT_SECONDS секунд, один запрос /fixtures?live=all — все матчи):
  1. событие VAR с отменой гола («Goal cancelled», «Goal Disallowed - ...») -> пуш;
  2. счёт у матча уменьшился с прошлого прохода (гол сняли) -> пуш, детали берём из
     /fixtures/events этого матча (на случай, если в лайв-ответе событий нет).
Повторно об одной отмене не пишет. Старые отмены у матча, впервые увиденного
(например, после деплоя), не присылает. Состояние: var_alerts.json на диске Render.
Пуш только в личку админа.
"""
import json
import os
from datetime import datetime, timedelta
from threading import Lock

from app.config import Config
from botcore.common import DATA_DIR, logger

__all__ = ['var_alerts_job', 'is_goal_cancel', 'alert_text', 'set_path']

FRESH_MINUTES = 3        # у впервые увиденного матча пушим только отмены за последние N минут
KEEP_HOURS = 6           # сколько хранить состояние по матчу после последнего появления в лайве

_DETAIL_RU = {
    'goal cancelled': 'гол отменён',
    'goal disallowed - offside': 'гол отменён: офсайд',
    'goal disallowed - handball': 'гол отменён: игра рукой',
    'goal disallowed - foul': 'гол отменён: фол',
    'goal disallowed': 'гол отменён',
}

_path = None
_lock = Lock()


def set_path(p):
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'var_alerts.json')


def _load():
    try:
        with open(_file(), 'r', encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save(d):
    with _lock:
        tmp = _file() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(tmp, _file())


def _api():
    from botcore.football_api import football_api
    return football_api._make_request


def is_goal_cancel(ev):
    """Событие API-Football -> True, если это отмена гола по VAR."""
    if (ev.get('type') or '').lower() != 'var':
        return False
    det = (ev.get('detail') or '').lower()
    return 'goal' in det and ('cancel' in det or 'disallow' in det)


def _minute(ev):
    t = ev.get('time') or {}
    el = t.get('elapsed') or 0
    return f"{el}+{t['extra']}" if t.get('extra') else f"{el}"


def _ev_key(ev):
    t = ev.get('time') or {}
    return 'var:%s:%s:%s:%s' % (t.get('elapsed'), t.get('extra'),
                               (ev.get('team') or {}).get('id'), (ev.get('detail') or '').lower())


def _detail_ru(det):
    d = (det or '').strip().lower()
    return _DETAIL_RU.get(d) or ('гол отменён' + (f' ({det})' if det else ''))


def alert_text(fx, ev=None, prev=None):
    """Текст пуша. fx — элемент ответа /fixtures, ev — событие VAR (или None), prev — счёт до отката."""
    teams = fx.get('teams') or {}
    home = (teams.get('home') or {}).get('name') or '?'
    away = (teams.get('away') or {}).get('name') or '?'
    lg = fx.get('league') or {}
    league = ', '.join(x for x in (lg.get('country'), lg.get('name')) if x)
    g = fx.get('goals') or {}
    st = ((fx.get('fixture') or {}).get('status') or {})
    lines = ['🚫 VAR: гол отменён', f'⚽ {home} — {away}' + (f' ({league})' if league else '')]
    if ev:
        who = (ev.get('team') or {}).get('name') or ''
        player = (ev.get('player') or {}).get('name') or ''
        lines.append(f"{_minute(ev)}' " + ', '.join(x for x in (who, player) if x) + f' — {_detail_ru(ev.get("detail"))}')
    lines.append(f"Счёт сейчас: {g.get('home')}:{g.get('away')}" + (f" ({st.get('elapsed')}')" if st.get('elapsed') else ''))
    if prev:
        lines.append(f'До отмены было: {prev[0]}:{prev[1]}')
    lines.append('Проверь лайв в БК: счёт там мог ещё не откатиться.')
    return '\n'.join(lines)


def var_alerts_job(request=None, notify=None, now=None):
    """Один проход. request/notify подменяются в тестах. -> число отправленных пушей."""
    request = request or _api()
    if notify is None:
        from botcore import app_tools
        notify = app_tools.notify_admin_plain
    now = now or datetime.utcnow()
    data = _load()
    sent = 0

    live = request('/fixtures', {'live': 'all'})
    if live is None:
        return 0
    for f in live.get('response') or []:
        fx = f.get('fixture') or {}
        fid = str(fx.get('id'))
        g = f.get('goals') or {}
        if g.get('home') is None or g.get('away') is None:
            continue
        score = [int(g['home']), int(g['away'])]
        el = ((fx.get('status') or {}).get('elapsed')) or 0
        rec = data.get(fid)
        first = rec is None
        if first:
            rec = data[fid] = {'score': score, 'sent': []}
        rec['seen'] = now.isoformat(timespec='seconds')
        sent_keys = set(rec.get('sent') or [])
        events = f.get('events')

        to_send = []   # (event или None, прежний счёт или None)
        prev = rec.get('score') or score
        if not first and (score[0] < prev[0] or score[1] < prev[1]):
            # гол сняли: ищем событие VAR, чтобы написать, кто и почему
            evs = events
            if not any(is_goal_cancel(e) for e in (evs or [])):
                det = request('/fixtures/events', {'fixture': fid})
                evs = (det or {}).get('response') or evs or []
            cancels = [e for e in evs or [] if is_goal_cancel(e)]
            ev = cancels[-1] if cancels else None
            if ev is None or _ev_key(ev) not in sent_keys:
                to_send.append((ev, prev))
            if ev:
                sent_keys.add(_ev_key(ev))
            else:
                rec['drop_el'] = el   # событие VAR может прийти позже — второй пуш о той же отмене не нужен
            events = evs

        for ev in events or []:
            if not is_goal_cancel(ev):
                continue
            k = _ev_key(ev)
            if k in sent_keys:
                continue
            sent_keys.add(k)
            ev_min = ((ev.get('time') or {}).get('elapsed')) or 0
            if first and el - ev_min > FRESH_MINUTES:
                continue          # старая отмена у матча, который бот видит впервые
            if rec.get('drop_el') is not None and abs(ev_min - rec['drop_el']) <= 5:
                rec.pop('drop_el', None)
                continue          # об этой отмене уже написали по откату счёта
            to_send.append((ev, None))

        for ev, p in to_send:
            try:
                if notify(alert_text(f, ev, p)):
                    sent += 1
            except Exception as e:
                logger.warning(f"var_alerts notify: {e}")
        rec['score'] = score
        rec['sent'] = sorted(sent_keys)

    cutoff = (now - timedelta(hours=KEEP_HOURS)).isoformat(timespec='seconds')
    for fid in [k for k, v in data.items() if (v.get('seen') or '') < cutoff]:
        data.pop(fid, None)
    try:
        _save(data)
    except Exception as e:
        logger.warning(f"var_alerts save: {e}")
    if sent:
        logger.info(f"🚫 VAR: отправлено пушей об отмене гола: {sent}")
    return sent
