# -*- coding: utf-8 -*-
"""
Матчи на сегодня (МСК) вне лиг бота: карточки идущих матчей во вкладке «Лайв» (live_cards)
и список на весь день по кнопке «Другие лиги сегодня» (today).

Только просмотр: в поиск, ставки и бумажные стратегии эти матчи не попадают.
Запросы за одно обновление (не чаще раза в CACHE_SECONDS и только при открытой вкладке):
/fixtures?date= на все лиги, /fixtures?live=all ради VAR, /fixtures?ids= (события и статистика,
по 20 матчей) и /odds/live (лайв-кэфы всех матчей).

Есть ли VAR в лиге, API не сообщает, поэтому смотрим последние LEAGUE_LAST сыгранных матчей: было ли
хоть одно событие VAR. Проверка идёт в фоне (3 запроса на лигу) и хранится LEAGUE_TTL_DAYS дней.
"""
import json
import os
import time
from datetime import datetime
from threading import Lock, Thread

from botcore import week_matches
from botcore.common import DATA_DIR, logger

CACHE_SECONDS = 20
DETAILS_TTL = 25            # секунд: события открытого матча
LEAGUE_LAST = 40
LEAGUE_TTL_DAYS = 14
LIVE = ('1H', 'HT', '2H', 'ET', 'BT', 'P', 'LIVE', 'INT', 'SUSP')
OFF = ('PST', 'CANC', 'ABD')

_cache = {}                 # {'date', 'at', 'rows'}
_var = {}                   # fixture_id -> события VAR (живут до смены дня: в live=all матч пропадает после финала)
_live_cache = {}            # {'at', 'cards'}
_lock = Lock()
_live_lock = Lock()
_scan_lock = Lock()
_path = None


def set_path(p):
    """Тесты подставляют временный файл."""
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'var_leagues.json')


def _load_leagues():
    try:
        with open(_file(), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _fresh(rec, now_ts):
    return bool(rec) and now_ts - rec['at'] < LEAGUE_TTL_DAYS * 86400


def _is_var(ev):
    return (ev.get('type') or '').lower() == 'var'


def _count_var(league_id, request):
    """-> (матчей с VAR, проверено матчей) или None, если API не ответил."""
    last = request('/fixtures', {'league': league_id, 'last': LEAGUE_LAST})
    if not last or 'response' not in last:
        return None
    ids = [str(f['fixture']['id']) for f in last['response'] or []]
    hit = 0
    for i in range(0, len(ids), 20):
        data = request('/fixtures', {'ids': '-'.join(ids[i:i + 20])})
        if not data or 'response' not in data:
            return None
        hit += sum(any(_is_var(e) for e in f.get('events') or []) for f in data['response'] or [])
    return hit, len(ids)


def scan_leagues(league_ids, request=None, now_ts=None):
    """Проверяет лиги, по которым нет свежего ответа. Второй одновременный запуск выходит сразу."""
    if not _scan_lock.acquire(blocking=False):
        return 0
    try:
        if request is None:
            from botcore.football_api import football_api
            request = football_api._make_request
        now_ts = time.time() if now_ts is None else now_ts
        data, done = _load_leagues(), 0
        for lid in league_ids:
            if _fresh(data.get(str(lid)), now_ts):
                continue
            res = _count_var(lid, request)
            if res is None:
                continue                 # спросим при следующем открытии
            data[str(lid)] = {'var': res[0], 'n': res[1], 'at': now_ts}
            done += 1
            tmp = _file() + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            os.replace(tmp, _file())
        return done
    except Exception as e:
        logger.warning(f"other_matches, проверка VAR по лигам: {e}")
        return 0
    finally:
        _scan_lock.release()


def _remember_var(request):
    from botcore.var_bets import is_goal_cancel, var_text
    data = request('/fixtures', {'live': 'all'})
    for f in (data or {}).get('response') or []:
        evs = [e for e in f.get('events') or [] if _is_var(e)]
        if evs:
            _var[(f.get('fixture') or {}).get('id')] = [
                {'minute': (e.get('time') or {}).get('elapsed'), 'text': var_text(e), 'cancel': is_goal_cancel(e)}
                for e in evs]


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
            'home_id': (tm.get('home') or {}).get('id'), 'away_id': (tm.get('away') or {}).get('id'),
            'league_id': lg.get('id'), 'league': lg.get('name') or '', 'country': lg.get('country') or '',
            'country_code': code}


def today(request=None, now_ts=None, scan=True):
    """-> {'date', 'matches', 'var_checking'}; None — API не ответил и свежего списка за сегодня нет."""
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
                if not same_day:
                    _var.clear()
                if any(r['state'] == 'live' for r in rows):
                    _remember_var(request)
                _cache.update(date=date, at=now_ts, rows=rows)
            elif not same_day:
                return None
        rows = _cache['rows']
        leagues = _load_leagues()
        ids = sorted({r['league_id'] for r in rows if r['league_id']})
        # None — ещё не проверяли; «Мир» (товарищеские клубов) тоже проверяется как обычная лига
        has_var = {i: (leagues[str(i)]['var'] > 0 if str(i) in leagues else None) for i in ids}
        stale = [i for i in ids if not _fresh(leagues.get(str(i)), now_ts)]
        out = [{**r, 'var': _var.get(r['fixture_id']) or [], 'league_var': has_var.get(r['league_id'])} for r in rows]
    if stale and scan:
        Thread(target=scan_leagues, args=(stale,), daemon=True).start()
    return {'date': date, 'matches': out, 'var_checking': bool(stale)}


def _card(row, league_var=None):
    """Строка списка -> карточка в формате /api/live."""
    has_score = row['home_goals'] is not None and row['away_goals'] is not None
    kick = datetime.fromtimestamp(row['ts'], week_matches.MSK) if row['ts'] else None
    return {**row, 'other': True, 'is_live': row['state'] == 'live', 'is_final': row['state'] == 'final',
            'score': f"{row['home_goals']}:{row['away_goals']}" if has_score else None,
            'match_time': kick.strftime('%d.%m.%Y %H:%M') if kick else '',
            'best_bet': {}, 'league_var': league_var}


def live_odds_view(odds, goals):
    """Разобранная лайв-линия -> {'x12', 'total', 'h1'}: 1X2 и тоталы «голов сейчас + 0.5». None — кэфов нет."""
    line = '%.1f' % (goals + 0.5)
    out = {'x12': (odds or {}).get('1x2') or None, 'line': line,
           'total': ((odds or {}).get('ou') or {}).get(line), 'h1': ((odds or {}).get('ou1h') or {}).get(line)}
    return out if out['x12'] or out['total'] or out['h1'] else None


def _fill_live(cards, request):
    """События, статистика и лайв-кэфы для идущих матчей."""
    from botcore import live_extras
    from botcore.ht_stats import _parse_live_odds
    from botcore.live_probable import _live_odds_map
    ids = [str(c['fixture_id']) for c in cards]
    for i in range(0, len(ids), 20):
        live_extras.prime_details(((request('/fixtures', {'ids': '-'.join(ids[i:i + 20])}) or {}).get('response')))
    odds = _live_odds_map(request, _parse_live_odds) if cards else {}
    for c in cards:
        if c['score']:
            c['live_odds'] = live_odds_view(odds.get(str(c['fixture_id'])), c['home_goals'] + c['away_goals'])
        d = (live_extras._details_cache.get(c['fixture_id']) or (0, None))[1]
        if d:
            c['stats'], c['events'] = d['stats'], d['events']


def live_cards(request=None, now_ts=None, scan=True):
    """Идущие матчи других лиг карточками как в «Лайве»: сначала с отменой гола, потом лиги с VAR.
    -> {'matches', 'var_checking'}; None — API не ответил."""
    from botcore import live_extras
    if request is None:
        from botcore.football_api import football_api
        request = football_api._make_request
    now_ts = time.time() if now_ts is None else now_ts
    with _live_lock:
        if _live_cache and now_ts - _live_cache['at'] < CACHE_SECONDS:
            return _live_cache['res']
        day = today(request, now_ts, scan)
        if day is None:
            return None
        cards = [_card(r, r['league_var']) for r in day['matches'] if r['state'] == 'live']
        _fill_live(cards, request)
        live_extras.enrich_live(cards, request, fetch_details=False)

        def rank(c):
            cancels = [e for e in c.get('events') or [] if e['kind'] == 'var']
            return (0 if cancels else 1 if c['league_var'] else 2, c['ts'] or 0, c['fixture_id'])
        cards.sort(key=rank)
        res = {'matches': cards, 'var_checking': day['var_checking']}
        _live_cache.update(at=now_ts, res=res)
        return res


def match_card(fixture_id, request=None):
    """Матч из сегодняшнего списка в формате карточки /api/live. None — такого матча в списке нет."""
    from botcore import live_extras
    with _lock:
        row = next((r for r in _cache.get('rows') or [] if r['fixture_id'] == fixture_id), None)
    if row is None:
        return None
    m = _card(row)
    if m['is_live'] or m['is_final']:
        d = live_extras.live_details(fixture_id, request, ttl=DETAILS_TTL)
        if d:
            m['stats'], m['events'] = d['stats'], d['events']
    live_extras.enrich_live([m], request)
    m['live_odds'] = next((c.get('live_odds') for c in (_live_cache.get('res') or {}).get('matches') or []
                           if c['fixture_id'] == fixture_id), None)
    return m
