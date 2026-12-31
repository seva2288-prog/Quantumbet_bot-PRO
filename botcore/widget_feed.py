# -*- coding: utf-8 -*-
"""Данные для виджета на экран «Домой» (айфон): ближайшие ставки, счёт идущих матчей, последние итоги.

Адрес /widget.json открыт без токена: в виджете нельзя хранить секреты. Поэтому здесь нет банка,
сумм ставок и прибыли в деньгах, только сами прогнозы и доля побед."""
import re
import time
from datetime import datetime, timedelta, timezone

from botcore.common import TIMEZONE_OFFSET, app, jsonify, logger, storage
from botcore.lm_helpers import _fetch_live_batch, app_filter

__all__ = ['widget_json']

CACHE_SEC = 60
NEXT_MAX = 20
DONE_MAX = 14
FORM_DAYS = 30
STALE_AFTER = 4 * 3600          # матч давно кончился, а итог не посчитан: в «ближайших» ему не место
_MSK = timezone(timedelta(hours=TIMEZONE_OFFSET))
_PLAYING = {'1H', 'HT', '2H', 'ET', 'BT', 'P', 'SUSP', 'INT', 'LIVE'}
_FINISHED = {'FT', 'AET', 'PEN'}
_cache = {'ts': 0.0, 'data': None}


def _kick(rec):
    """Начало матча в секундах UTC (match_time хранится по МСК) или None."""
    try:
        return int(datetime.strptime(rec.get('match_time') or '', '%d.%m.%Y %H:%M').replace(tzinfo=_MSK).timestamp())
    except (TypeError, ValueError):
        return None


def _num(v):
    try:
        return round(float(v), 2) or None
    except (TypeError, ValueError):
        return None


def _row(rec, kick):
    label = re.sub(r'[^\w\s.,+\-−()/:%]', '', str(rec.get('bet') or '')).strip()
    return {'id': rec.get('fixture_id'), 'h': rec.get('home') or '?', 'a': rec.get('away') or '?',
            'l': rec.get('league') or '', 't': kick * 1000, 'b': label, 'o': _num(rec.get('odds'))}


def _live(fx):
    """[голы хозяев, голы гостей, минута, стадия] идущего или закончившегося матча, иначе None."""
    st = ((fx or {}).get('fixture') or {}).get('status') or {}
    goals = (fx or {}).get('goals') or {}
    stage = st.get('short')
    if stage not in _PLAYING | _FINISHED:
        return None
    return [goals.get('home') or 0, goals.get('away') or 0, st.get('elapsed') or 0,
            'FT' if stage in _FINISHED else 'HT' if stage == 'HT' else 'LIVE']


def build(history, now, live_batch=None):
    """history: записи ставок; now: секунды UTC; live_batch(дата) -> {fixture_id: матч API-Football}."""
    upcoming, done = [], []
    for rec in history:
        kick = _kick(rec)
        if kick is None:
            continue
        if rec.get('result') in ('win', 'loss', 'push'):
            done.append((kick, rec))
        elif rec.get('result') in ('pending', None) and kick > now - STALE_AFTER:
            upcoming.append((kick, rec))
    upcoming.sort(key=lambda x: x[0])
    done.sort(key=lambda x: x[0], reverse=True)

    started = {datetime.fromtimestamp(k, _MSK).strftime('%Y-%m-%d') for k, _ in upcoming if k <= now}
    scores = {}
    if live_batch:
        for day in sorted(started):
            scores.update(live_batch(day) or {})

    rows = []
    for kick, rec in upcoming[:NEXT_MAX]:
        prob = _num(rec.get('prob'))
        rows.append({**_row(rec, kick), 'm': _num(rec.get('min_odds')), 'p': round(prob) if prob else None,
                     's': _live(scores.get(rec.get('fixture_id'))) if kick <= now else None})
    recent = [r for k, r in done if k > now - FORM_DAYS * 86400]
    wins = sum(r['result'] == 'win' for r in recent)
    stake = sum(r.get('stake') or 0 for r in recent)
    profit = sum(r.get('profit') or 0 for r in recent)
    return {
        'at': int(now * 1000), 'next': rows,
        'done': [{**_row(r, k), 'r': r['result'],
                  's': [r.get('home_goals'), r.get('away_goals')]} for k, r in done[:DONE_MAX]],
        'form': {'days': FORM_DAYS, 'w': wins, 'n': sum(r['result'] != 'push' for r in recent),
                 'roi': round(profit / stake * 100, 1) if stake else None},
    }


@app.route('/widget.json', methods=['GET'])
def widget_json():
    now = time.time()
    if _cache['data'] is None or now - _cache['ts'] > CACHE_SEC:
        try:
            _cache['data'] = build(app_filter(storage.load_history()), now, _fetch_live_batch)
            _cache['ts'] = now
        except Exception as e:
            logger.exception(f"widget: {e}")
            if _cache['data'] is None:
                return jsonify({'status': 'error'}), 503
    return jsonify(_cache['data'])
