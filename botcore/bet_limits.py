# -*- coding: utf-8 -*-
"""
Дневной лимит для «Моих ставок»: сколько можно поставить и сколько проиграть за день.

День календарный, по МСК.
    поставлено = сумма ставок, записанных сегодня (возвраты не считаются)
    проигрыш   = минус по матчам, которые начались сегодня (выигрыши его уменьшают);
                 если времени матча нет, берётся день записи ставки
    в игре     = ещё не рассчитанные ставки на сегодняшние матчи

Лимит только предупреждает: ставка в конторе уже сделана, и запретить запись значило бы испортить учёт.
Хранилище: data/bet_limits.json.
"""
from datetime import datetime, timedelta, timezone

from botcore import app_tools, my_bets

FILE = 'bet_limits.json'
KEYS = ('stake', 'loss')
MSK = timezone(timedelta(hours=3))


def _limit(v):
    """Число > 0 или None (пусто и 0 выключают лимит)."""
    if v is None or str(v).strip() == '':
        return None
    try:
        x = float(str(v).replace(' ', '').replace(',', '.'))
    except ValueError:
        raise ValueError('лимит: нужно число')
    if not 0 <= x <= 10 ** 9:
        raise ValueError('лимит: нужно число от 0')
    return round(x, 2) or None


def get_limits():
    raw = app_tools._read_json(FILE, {}) or {}
    return {k: raw.get(k) for k in KEYS}


def save_limits(data):
    out = get_limits()
    out.update({k: _limit(data[k]) for k in KEYS if k in data})
    app_tools._write_json(FILE, out)
    return out


def _msk_day(utc_text):
    t = datetime.strptime(utc_text, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    return t.astimezone(MSK).strftime('%Y-%m-%d')


def status(now=None, rows=None):
    """Лимиты, расход за сегодня и остаток (None, если лимит не задан)."""
    today = (now or datetime.now(timezone.utc)).astimezone(MSK).strftime('%Y-%m-%d')
    rows = my_bets.list_bets(5000) if rows is None else rows
    lim = get_limits()
    staked = sum(r['stake'] for r in rows
                 if _msk_day(r['created_at']) == today and r['result'] not in ('push', 'void'))
    of_day = [r for r in rows if _msk_day(r['kickoff_utc'] or r['created_at']) == today]
    loss = max(0.0, -sum(r['profit'] or 0 for r in of_day))
    pending = sum(r['stake'] for r in of_day if r['result'] == 'pending')

    def left(limit, used):
        return None if limit is None else round(max(0.0, limit - used), 2)
    return {'day': today, 'limits': lim, 'staked': round(staked, 2), 'loss': round(loss, 2),
            'pending': round(pending, 2),
            'left': {'stake': left(lim['stake'], staked), 'loss': left(lim['loss'], loss)}}
