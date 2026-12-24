# -*- coding: utf-8 -*-
"""
Матчи на сегодня (МСК) вне лиг бота: список для кнопки «Другие лиги» во вкладке «Лайв».

Только просмотр: в поиск, ставки и бумажные стратегии эти матчи не попадают.
Один запрос /fixtures?date=... на все лиги, ответ живёт CACHE_SECONDS, поэтому открытая
вкладка стоит не больше 2 запросов в минуту.
"""
import time
from threading import Lock

from botcore import week_matches

CACHE_SECONDS = 30
LIVE = ('1H', 'HT', '2H', 'ET', 'BT', 'P', 'LIVE', 'INT', 'SUSP')
OFF = ('PST', 'CANC', 'ABD')

_cache = {}                 # {'date', 'at', 'rows'}
_lock = Lock()


def _state(short):
    if short in LIVE:
        return 'live'
    if short in week_matches.FINISHED:
        return 'final'
    return 'off' if short in OFF else 'soon'


def _row(f):
    fx, lg, tm = f.get('fixture') or {}, f.get('league') or {}, f.get('teams') or {}
    st, goals = fx.get('status') or {}, f.get('goals') or {}
    # флаг приходит ссылкой .../flags/tr.svg: по коду страны приложение само берёт русское название
    code = str(lg.get('flag') or '').rsplit('/', 1)[-1].split('.')[0].lower()
    return {'fixture_id': fx.get('id'), 'ts': fx.get('timestamp'), 'state': _state(st.get('short')),
            'status': st.get('short'), 'minute': st.get('elapsed'), 'extra': st.get('extra'),
            'home': (tm.get('home') or {}).get('name') or '?', 'away': (tm.get('away') or {}).get('name') or '?',
            'home_goals': goals.get('home'), 'away_goals': goals.get('away'),
            'league_id': lg.get('id'), 'league': lg.get('name') or '', 'country': lg.get('country') or '',
            'country_code': code}


def today(request=None, now_ts=None):
    """-> {'date', 'matches'}; None — API не ответил и свежего списка за сегодня нет."""
    date = week_matches.msk_now().strftime('%Y-%m-%d')
    now_ts = time.time() if now_ts is None else now_ts
    with _lock:
        same_day = _cache.get('date') == date
        if not same_day or now_ts - _cache['at'] >= CACHE_SECONDS:
            if request is None:
                from botcore.football_api import football_api
                request = football_api._make_request
            data = request('/fixtures', {'date': date, 'timezone': 'Europe/Moscow'})
            if data and 'response' in data:
                from botcore.lm_helpers import _app_league_ids
                own = set(_app_league_ids())
                rows = [_row(f) for f in data['response'] or [] if (f.get('league') or {}).get('id') not in own]
                rows.sort(key=lambda r: (r['ts'] or 0, r['fixture_id'] or 0))
                _cache.update(date=date, at=now_ts, rows=rows)
            elif not same_day:
                return None
        return {'date': date, 'matches': _cache['rows']}
