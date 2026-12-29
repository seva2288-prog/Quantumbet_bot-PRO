# -*- coding: utf-8 -*-
"""
Бумажная стратегия «Составы»: успевает ли рынок за стартовыми составами.

Идея (формула 5): за ~час до матча публикуются составы. Если команда выходит без
нескольких своих основных игроков (ротация, травмы), справедливая цена должна сдвинуться.
Pinnacle реагирует быстро, но не мгновенно; остальные букмекеры — медленнее.
На football-data этого не проверить (там нет составов и времени публикации), поэтому
проверяем вживую: ставки только записываются в CLV-трекер, без сигналов и автоставок.

Формула:
    основа команды = игроки, которые выходили в старте ≥ 3 раз из 5 последних матчей
    R = сколько игроков основы НЕТ в сегодняшнем старте (0…11)
    Δ = R_хозяев − R_гостей
    |Δ| ≥ LINEUP_DELTA_MIN  ->  paper_lineup:     П команды с меньшей ротацией
                                paper_lineup_inv: П команды с большей ротацией (инверсия)
Кэф — лучший реальный в момент публикации составов, CLV — к закрытию Pinnacle.
Если CLV у paper_lineup стабильно > 0, рынок отстаёт от составов и это можно ставить.

Запросы к API-Football: 1 список матчей за 10 мин + на матч 1 (составы) + 1 (кэфы)
+ до 2×6 на «основу» команд (последние 5 матчей кэшируются на диске).
"""
import json
import os
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.config import Config
from botcore import market
from botcore.common import DATA_DIR, logger

WINDOW_MIN = (3, 75)          # матч начинается через 3…75 минут
LAST_N = 5                    # по скольким прошлым матчам считаем основу
CORE_MIN_STARTS = 3           # «основа» = ≥3 старта из 5
NAMES = {'paper_lineup': 'Бумага: составы (против ротации)',
         'paper_lineup_inv': 'Бумага: составы, инверсия (за ротацию)'}

_lock = Lock()
_path = None


def set_path(p):
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'lineups_paper.json')


def _load():
    try:
        with open(_file(), encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        d = {}
    d.setdefault('done', {})       # fixture_id -> время обработки
    d.setdefault('xi', {})         # fixture_id -> {team_id: [player ids]} прошлых матчей
    d.setdefault('log', [])        # все обработанные матчи с R и вероятностями
    d.setdefault('names', {})      # player id -> имя (для блока «кто не вышел»)
    return d


def _save(d):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=3)).strftime('%Y-%m-%d')
    d['done'] = {k: v for k, v in d['done'].items() if v >= cutoff}
    if len(d['xi']) > 4000:
        d['xi'] = dict(list(d['xi'].items())[-3000:])
    d['log'] = d['log'][-5000:]
    if len(d['names']) > 30000:
        d['names'] = dict(list(d['names'].items())[-20000:])
    tmp = _file() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, _file())


def _api():
    from botcore.football_api import football_api
    return football_api._make_request


# ------------------------------------------------------------
# формула
# ------------------------------------------------------------
def starters(lineup_item):
    """Элемент ответа /fixtures/lineups -> множество id игроков старта."""
    out = set()
    for p in (lineup_item or {}).get('startXI') or []:
        pid = ((p or {}).get('player') or {}).get('id')
        if pid:
            out.add(int(pid))
    return out


def core_players(past_xis, min_starts=CORE_MIN_STARTS):
    """Списки стартов прошлых матчей -> множество игроков основы."""
    cnt = {}
    for xi in past_xis:
        for pid in set(xi):
            cnt[pid] = cnt.get(pid, 0) + 1
    return {pid for pid, n in cnt.items() if n >= min_starts}


def rotation(today_xi, past_xis):
    """R: сколько игроков основы нет в старте. None, если истории мало."""
    if len(past_xis) < CORE_MIN_STARTS:
        return None
    core = core_players(past_xis)
    if not core:
        return None
    return len(core - set(today_xi))


def missing_core(today_xi, past_xis, names=None):
    """Игроки основы, которых нет в старте: [(id, имя)], по числу стартов из LAST_N."""
    if len(past_xis) < CORE_MIN_STARTS:
        return []
    cnt = {}
    for xi in past_xis:
        for pid in set(xi):
            cnt[pid] = cnt.get(pid, 0) + 1
    miss = [pid for pid in core_players(past_xis) if pid not in set(today_xi)]
    miss.sort(key=lambda pid: -cnt[pid])
    names = names or {}
    return [{'id': pid, 'name': names.get(str(pid)) or f'игрок #{pid}', 'starts': cnt[pid]} for pid in miss]


def decide(r_home, r_away, delta_min=None):
    """-> (сторона против ротации, сторона инверсии) или None. Стороны: 'П1' / 'П2'."""
    if r_home is None or r_away is None:
        return None
    delta_min = delta_min or getattr(Config, 'LINEUP_DELTA_MIN', 3)
    d = r_home - r_away
    if d >= delta_min:
        return 'П2', 'П1'          # у хозяев больше ротации -> против хозяев
    if -d >= delta_min:
        return 'П1', 'П2'
    return None


# ------------------------------------------------------------
# данные
# ------------------------------------------------------------
def _lineups(fid, request, names=None):
    data = request('/fixtures/lineups', {'fixture': fid}) or {}
    items = data.get('response') or []
    if names is not None:                       # имена из старта и запаса: запас — это часто «не вышедшие»
        for it in items:
            for p in ((it or {}).get('startXI') or []) + ((it or {}).get('substitutes') or []):
                pl = (p or {}).get('player') or {}
                if pl.get('id') and pl.get('name'):
                    names[str(pl['id'])] = pl['name']
    return {int((it.get('team') or {}).get('id') or 0): starters(it) for it in items}


def _past_xis(team_id, before_fid, state, request):
    data = request('/fixtures', {'team': team_id, 'last': LAST_N + 1}) or {}
    out = []
    for m in data.get('response') or []:
        fx = m.get('fixture') or {}
        pf = fx.get('id')
        if not pf or pf == before_fid or (fx.get('status') or {}).get('short') not in ('FT', 'AET', 'PEN'):
            continue
        key = str(pf)
        if key not in state['xi']:
            state['xi'][key] = {str(k): sorted(v) for k, v in _lineups(pf, request, state['names']).items()}
        xi = state['xi'][key].get(str(team_id))
        if xi:
            out.append(xi)
        if len(out) >= LAST_N:
            break
    return out


def lineups_job(request=None, get_odds=None, record=None, now=None):
    """Раз в 10 минут: матчи, до которых 3–75 минут и уже есть составы. -> число новых записей."""
    if not getattr(Config, 'LINEUP_PAPER_ENABLED', True):
        return 0
    from botcore import clv_tracker, strategy_auto
    from botcore.common import parse_match_time_to_msk
    request = request or _api()
    get_odds = get_odds or clv_tracker.fetch_fixture_odds
    record = record or strategy_auto.submit
    now = now or datetime.now(timezone.utc)
    from botcore import experiment
    leagues = set(getattr(Config, 'LEAGUES', []) or []) - set(experiment.league_ids())
    added = 0
    with _lock:
        state = _load()
        data = request('/fixtures', {'date': now.strftime('%Y-%m-%d'), 'timezone': 'UTC'}) or {}
        for m in data.get('response') or []:
            fx, lg, teams = m.get('fixture') or {}, m.get('league') or {}, m.get('teams') or {}
            fid = fx.get('id')
            if not fid or str(fid) in state['done'] or (leagues and lg.get('id') not in leagues):
                continue
            if (fx.get('status') or {}).get('short') not in ('NS', 'TBD'):
                continue
            try:
                kick = datetime.fromisoformat(str(fx.get('date')).replace('Z', '+00:00'))
            except Exception:
                continue
            mins = (kick - now).total_seconds() / 60
            if not WINDOW_MIN[0] <= mins <= WINDOW_MIN[1]:
                continue
            hid = int((teams.get('home') or {}).get('id') or 0)
            aid = int((teams.get('away') or {}).get('id') or 0)
            today = _lineups(fid, request, state['names'])
            if not today.get(hid) or not today.get(aid):
                continue                      # составов ещё нет — попробуем через 10 минут
            state['done'][str(fid)] = now.strftime('%Y-%m-%d %H:%M')
            past_h = _past_xis(hid, fid, state, request)
            past_a = _past_xis(aid, fid, state, request)
            r_h = rotation(today[hid], past_h)
            r_a = rotation(today[aid], past_a)
            odds = get_odds(fid)
            fair = market.fair_probabilities(odds).get('1x2') if odds else None
            entry = {'fid': fid, 'at': now.strftime('%Y-%m-%d %H:%M'), 'min_to_ko': round(mins),
                     'league': lg.get('name', ''), 'home': (teams.get('home') or {}).get('name', ''),
                     'away': (teams.get('away') or {}).get('name', ''), 'r_home': r_h, 'r_away': r_a,
                     'probs': fair['probs'] if fair else None, 'prob_source': fair['source'] if fair else None,
                     'miss_home': [m['name'] for m in missing_core(today[hid], past_h, state['names'])],
                     'miss_away': [m['name'] for m in missing_core(today[aid], past_a, state['names'])]}
            state['log'].append(entry)
            sides = decide(r_h, r_a)
            if not sides or not fair:
                continue
            pick = {'fixture_id': fid, 'home': entry['home'], 'away': entry['away'],
                    'league': entry['league'], 'league_id': lg.get('id'),
                    'match_time': parse_match_time_to_msk(fx.get('date', ''))}
            for source, sel in zip(('paper_lineup', 'paper_lineup_inv'), sides):
                mkt, parts, price_key = market.SELECTIONS[sel]
                price, book = market.best_price(odds, price_key)
                if price <= 1.0:
                    continue
                p = sum(fair['probs'][k] for k in parts)
                bb = {'type': market.BET_TYPE[sel], 'label': sel, 'odds': price, 'bookmaker': book,
                      'prob': round(p * 100, 1)}
                if record(pick, source=source, best_bet=bb):
                    added += 1
        _save(state)
    if added:
        logger.info(f"🧩 Составы: новых бумажных записей {added}")
    return added


def recent_log(limit=50):
    return _load()['log'][-limit:]


# ------------------------------------------------------------
# блок «кто не вышел» для приложения
# ------------------------------------------------------------
_REPORT_CACHE = {}
REPORT_TTL = 600


def lineup_report(fixture_id, request=None, now=None):
    """Составы матча: сколько и кого из основы нет у каждой команды.
    Сначала ищем в журнале бумажной стратегии, иначе считаем по запросу (кэш 10 минут)."""
    fid = int(fixture_id)
    now_ts = now if now is not None else datetime.now(timezone.utc).timestamp()
    for e in reversed(_load()['log']):
        if int(e.get('fid') or 0) == fid and 'miss_home' in e:
            return {'available': True, 'source': 'log', 'home': e.get('home'), 'away': e.get('away'),
                    'r_home': e.get('r_home'), 'r_away': e.get('r_away'),
                    'miss_home': e.get('miss_home') or [], 'miss_away': e.get('miss_away') or [],
                    'at': e.get('at')}
    hit = _REPORT_CACHE.get(fid)
    if hit and now_ts - hit[0] < REPORT_TTL:
        return hit[1]
    request = request or _api()
    data = request('/fixtures', {'id': fid}) or {}
    resp = data.get('response') or []
    if not resp:
        return {'available': False, 'reason': 'матч не найден'}
    teams = resp[0].get('teams') or {}
    hid = int((teams.get('home') or {}).get('id') or 0)
    aid = int((teams.get('away') or {}).get('id') or 0)
    out = {'home': (teams.get('home') or {}).get('name', ''), 'away': (teams.get('away') or {}).get('name', '')}
    with _lock:
        state = _load()
        today = _lineups(fid, request, state['names'])
        if not today.get(hid) or not today.get(aid):
            out.update(available=False, reason='составы ещё не опубликованы (обычно за час до матча)')
        else:
            past_h = _past_xis(hid, fid, state, request)
            past_a = _past_xis(aid, fid, state, request)
            mh = missing_core(today[hid], past_h, state['names'])
            ma = missing_core(today[aid], past_a, state['names'])
            out.update(available=True, source='live',
                       r_home=rotation(today[hid], past_h), r_away=rotation(today[aid], past_a),
                       miss_home=[m['name'] for m in mh], miss_away=[m['name'] for m in ma])
            _save(state)
    _REPORT_CACHE[fid] = (now_ts, out)
    return out
