# -*- coding: utf-8 -*-
"""
Матчи бота на неделю вперёд (Config.SEARCH_DAYS_AHEAD).

Один запрос /fixtures?date=... отдаёт все лиги дня, поэтому неделя стоит 8 запросов.
Отсюда список матчей берут поиск (odds_matches.get_matches_with_factors) и лента дат
в приложении (/api/week_matches).

Кэфы на дальние матчи API-Football обновляет примерно раз в сутки (обычно в 03:30–06:00 МСК),
а не каждые 4 часа, поэтому ставка на них появляется, только когда поиск застал свежую линию.
"""
import time
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.config import Config
from botcore.common import logger

MSK = timezone(timedelta(hours=3))
FINISHED = ('FT', 'AET', 'PEN', 'AWD', 'WO')

_cache = {}            # 'YYYY-MM-DD' -> (время загрузки, [матчи лиг бота])
_lock = Lock()

# итог последнего поиска: матчей впереди и сколько дальних ждут свежих кэфов
last_search = {'total': 0, 'waiting': 0}


def waiting_note():
    """Строка для отчёта о поиске: сколько матчей недели ждут обновления кэфов."""
    if not last_search['total']:
        return f"\n📅 На {days_ahead()} дн. вперёд матчей в лигах бота нет"
    return f"\n📅 Впереди матчей: {last_search['total']}, ждут свежих кэфов: {last_search['waiting']}"


def days_ahead():
    return max(0, int(getattr(Config, 'SEARCH_DAYS_AHEAD', 7)))


def msk_now():
    return datetime.now(MSK)


def _ttl(date, today):
    if date == today:
        return 60
    return 1800 if date > today else 6 * 3600


def day_fixtures(date, today=None, request=None, now_ts=None):
    """Матчи лиг бота на дату (МСК) в формате API-Football. None — API не ответил и в памяти пусто."""
    today = today or msk_now().strftime('%Y-%m-%d')
    now_ts = time.time() if now_ts is None else now_ts
    with _lock:
        hit = _cache.get(date)
    if hit and now_ts - hit[0] < _ttl(date, today):
        return hit[1]
    if request is None:
        from botcore.football_api import football_api
        request = football_api._make_request
    data = request('/fixtures', {'date': date, 'timezone': 'Europe/Moscow'})
    if not data or 'response' not in data:
        return hit[1] if hit else None
    from botcore import team_logos
    from botcore.lm_helpers import _app_league_ids
    ids = set(_app_league_ids())
    out = [f for f in data['response'] or [] if (f.get('league') or {}).get('id') in ids]
    team_logos.safe_remember(out)
    oldest = (datetime.strptime(today, '%Y-%m-%d') - timedelta(days=10)).strftime('%Y-%m-%d')
    with _lock:
        _cache[date] = (now_ts, out)
        for d in [d for d in _cache if d < oldest]:
            del _cache[d]
    return out


def dates(back=0, ahead=None, now=None):
    now = now or msk_now()
    ahead = days_ahead() if ahead is None else ahead
    return [(now + timedelta(days=i)).strftime('%Y-%m-%d') for i in range(-back, ahead + 1)]


def _kick_msk(f):
    ts = (f.get('fixture') or {}).get('timestamp')
    return datetime.fromtimestamp(ts, MSK) if ts else None


def has_upcoming(league_ids, day_list, now=None):
    """Есть ли в эти дни не начавшиеся матчи лиг league_ids. None — неизвестно (API не ответил)."""
    now = now or msk_now()
    ids, unknown = set(league_ids), False
    for d in day_list:
        fixtures = day_fixtures(d)
        if fixtures is None:
            unknown = True
            continue
        for f in fixtures:
            kick = _kick_msk(f)
            if (f['league'].get('id') in ids and kick and kick > now
                    and ((f.get('fixture') or {}).get('status') or {}).get('short') in ('NS', 'TBD')):
                return True
    return None if unknown else False


def next_match_day(league_ids, now=None):
    """Ближайший день недели с матчами этих лиг ('YYYY-MM-DD') или None."""
    return next((d for d in dates(now=now) if has_upcoming(league_ids, [d], now)), None)


def sync_kickoffs(fixtures, storage=None):
    """Матч перенесли после ставки: новое время в историю, кэш, автоставки и CLV-трекер.
    Иначе счёт ищется в старом дне, а закрывающая линия снимается не вовремя. -> число правок."""
    if storage is None:
        from app.database.storage import storage
    from botcore import clv_tracker
    from botcore.common import cache_lock
    new_time = {}
    for f in fixtures or []:
        fx = f.get('fixture') or {}
        kick = _kick_msk(f)
        if fx.get('id') and kick and (fx.get('status') or {}).get('short') == 'NS':
            new_time[fx['id']] = kick.strftime('%d.%m.%Y %H:%M')
    if not new_time:
        return 0

    def moved(items):
        return [x for x in items if x.get('result') in ('pending', None) and x.get('match_time')
                and new_time.get(x.get('fixture_id'), x['match_time']) != x['match_time']]

    history = storage.load_history()
    changed = moved(history)
    for b in changed:
        logger.info(f"🗓 Перенос: {b.get('home')} — {b.get('away')}: {b['match_time']} → {new_time[b['fixture_id']]}")
        b['match_time'] = new_time[b['fixture_id']]
    if changed:
        storage.save_history(history)

    # ключ автоставки содержит время матча: меняем вместе с кэшем, иначе ставка задвоится
    bets = storage.autobet_load_all()
    auto = moved(bets)
    for b in auto:
        b['match_time'] = new_time[b['fixture_id']]
        b['match_key'] = f"{b.get('home')}_{b.get('away')}_{b['match_time']}"
    if auto:
        storage.autobet_save_all(bets)
    with cache_lock:
        cache = storage.load_cache()
        cached = [m for k in ('top_matches', 'all_analyzed') for m in moved(cache.get(k) or [])]
        for m in cached:
            m['match_time'] = new_time[m['fixture_id']]
        if cached:
            storage.save_cache(cache)
    clv_tracker.update_kickoffs(new_time)
    return len(changed)


def week_view(back=0, ahead=None, now=None, history=None):
    """Данные ленты дат: дни подряд (и пустые) + матчи всех лиг бота со ставкой бота, если она есть."""
    from botcore.common import parse_match_time_to_msk
    now = now or msk_now()
    if history is None:
        from app.database.storage import storage
        history = storage.load_history()
    bets = {b['fixture_id']: b for b in history if b.get('fixture_id')}
    today = now.strftime('%Y-%m-%d')
    day_rows, rows, failed = [], [], []
    for d in dates(back, ahead, now):
        fixtures = day_fixtures(d, today)
        if fixtures is None:
            failed.append(d)
        day = []
        for f in fixtures or []:
            fx, lg, tm = f.get('fixture') or {}, f.get('league') or {}, f.get('teams') or {}
            home, away = tm.get('home') or {}, tm.get('away') or {}
            st, goals = fx.get('status') or {}, f.get('goals') or {}
            country, flag = Config.LEAGUE_COUNTRY.get(lg.get('id'), (lg.get('country') or '', ''))
            b = bets.get(fx.get('id'))
            day.append({
                'fixture_id': fx.get('id'), 'date': d,
                'match_time': parse_match_time_to_msk(fx.get('date', '')),
                'home': home.get('name', ''), 'away': away.get('name', ''),
                'home_id': home.get('id'), 'away_id': away.get('id'),
                'league': lg.get('name', ''), 'league_id': lg.get('id'),
                'country': country, 'country_flag': flag,
                'status': st.get('short') or 'NS', 'elapsed': st.get('elapsed'),
                'home_goals': goals.get('home'), 'away_goals': goals.get('away'),
                'bet': {k: b.get(k) for k in ('bet', 'odds', 'stake', 'result', 'source', 'min_odds')} if b else None,
                '_ts': fx.get('timestamp') or 0,
            })
        day.sort(key=lambda x: (x.pop('_ts'), x['fixture_id'] or 0))
        day_rows.append({'date': d, 'matches': len(day), 'bets': sum(1 for x in day if x['bet'])})
        rows.extend(day)
    return {'today': today, 'dates': day_rows, 'matches': rows, 'failed_dates': failed}
