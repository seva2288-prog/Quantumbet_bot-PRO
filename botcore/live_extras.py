# -*- coding: utf-8 -*-
"""
Дополнения к лайв-карточкам (/api/live):

1. Статус ставки по текущему счёту: проходит / не проходит / уже зашла / уже не зайдёт,
   и сколько голов ещё нужно (для тоталов).
2. «Мои ставки» на этот матч.
3. Живая статистика (удары, в створ, владение, угловые, карточки) и лента событий
   (голы, удаления, пенальти) — один запрос /fixtures?id= на идущий матч, кэш LIVE_DETAILS_TTL.
4. Линия Pinnacle до матча (botcore/line_watch) — для графика, если старых снимков нет.
5. Сигнал 85' (botcore/late85) — метка на карточке.
6. «Вероятные исходы» в лайве (botcore/live_probable) — из последнего прохода задачи, без запросов к API.
7. «Кто давит» за последние 10 минут (botcore/pressure) — из накопленных снимков статистики.

Все ошибки здесь глушатся: карточка без дополнений лучше, чем пустой экран Live.
"""
import time

from botcore.common import logger

LIVE_DETAILS_TTL = 60          # секунд: статистика матча обновляется не чаще раза в минуту
MAX_DETAILS = 12               # не больше стольких запросов статистики за один /api/live
_details_cache = {}

STAT_KEYS = (('Total Shots', 'shots'), ('Shots on Goal', 'on_target'), ('Ball Possession', 'possession'),
             ('Corner Kicks', 'corners'), ('Yellow Cards', 'yellow'), ('Red Cards', 'red'),
             ('expected_goals', 'xg'))

# подпись ставки бота / линии -> ряд line_watch
LINE_SERIES = {'П1': 'П1', 'X': 'Х', 'П2': 'П2', 'ТБ 2.5': 'ТБ 2.5', 'ТМ 2.5': 'ТМ 2.5',
               '1X': 'П1', 'X2': 'П2'}


def _goals_word(n):
    if n % 10 == 1 and n % 100 != 11:
        return 'гол'
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return 'гола'
    return 'голов'


def bet_status(selection, hg, ag, is_final=False):
    """Статус ставки на основное время при счёте hg:ag.
    -> {'state': 'won'|'lost'|'passing'|'failing', 'text': ...} или None для неизвестного исхода.
    won/lost — исход уже решён (тоталы, ОБЗ) или матч закончен."""
    if selection is None or hg is None or ag is None:
        return None
    hg, ag = int(hg), int(ag)
    total = hg + ag
    both = hg > 0 and ag > 0

    def res(ok, live_text_ok, live_text_bad):
        if is_final:
            return {'state': 'won' if ok else 'lost', 'text': 'Зашла' if ok else 'Не зашла'}
        return {'state': 'passing' if ok else 'failing', 'text': live_text_ok if ok else live_text_bad}

    if selection.startswith(('ТБ ', 'ТМ ')):
        try:
            line = float(selection.split()[1])
        except (IndexError, ValueError):
            return None
        need = int(line - total + 1) if total < line else 0      # сколько голов до прохода ТБ
        if selection.startswith('ТБ'):
            if total > line:
                return {'state': 'won', 'text': f'Уже зашла: {total} {_goals_word(total)}'}
            if is_final:
                return {'state': 'lost', 'text': 'Не зашла'}
            return {'state': 'failing', 'text': f'Нужно ещё {need} {_goals_word(need)}'}
        if total > line:
            return {'state': 'lost', 'text': f'Уже не зайдёт: {total} {_goals_word(total)}'}
        if is_final:
            return {'state': 'won', 'text': 'Зашла'}
        left = need - 1
        return {'state': 'passing',
                'text': 'Пока проходит' + (f': можно пропустить ещё {left} {_goals_word(left)}' if left > 0
                                           else ': следующий гол — проигрыш')}
    if selection == 'ОБЗ':
        if both:
            return {'state': 'won', 'text': 'Уже зашла: обе забили'}
        if is_final:
            return {'state': 'lost', 'text': 'Не зашла'}
        need = 'обеим' if total == 0 else ('гостям' if hg > 0 else 'хозяевам')
        return {'state': 'failing', 'text': f'Нужен гол {need}'}
    if selection == 'ОБЗ нет':
        if both:
            return {'state': 'lost', 'text': 'Уже не зайдёт: обе забили'}
        return res(True, 'Пока проходит', '')
    table = {
        'П1': (hg > ag, 'Проходит: хозяева ведут', 'Не проходит: хозяева не ведут'),
        'П2': (ag > hg, 'Проходит: гости ведут', 'Не проходит: гости не ведут'),
        'X': (hg == ag, 'Проходит: ничья', 'Не проходит: не ничья'),
        '1X': (hg >= ag, 'Проходит: хозяева не проигрывают', 'Не проходит: хозяева проигрывают'),
        'X2': (ag >= hg, 'Проходит: гости не проигрывают', 'Не проходит: гости проигрывают'),
        '12': (hg != ag, 'Проходит: кто-то ведёт', 'Не проходит: ничья'),
    }
    if selection not in table:
        return None
    ok, t_ok, t_bad = table[selection]
    return res(ok, t_ok, t_bad)


def _norm(label):
    from botcore import clv_tracker
    return clv_tracker.normalize_selection('', label)


# ------------------------------------------------------------
# статистика и события
# ------------------------------------------------------------
def parse_details(fx):
    """Элемент ответа /fixtures?id= -> {'stats': {'home': {...}, 'away': {...}}, 'events': [...]}"""
    teams = fx.get('teams') or {}
    hid = (teams.get('home') or {}).get('id')
    stats = {}
    for block in fx.get('statistics') or []:
        side = 'home' if (block.get('team') or {}).get('id') == hid else 'away'
        row = {}
        for st in block.get('statistics') or []:
            for api_key, key in STAT_KEYS:
                if st.get('type') == api_key:
                    v = st.get('value')
                    if isinstance(v, str) and v.endswith('%'):
                        v = v[:-1]
                    try:
                        row[key] = float(v) if key == 'xg' else int(float(v))
                    except (TypeError, ValueError):
                        row[key] = 0 if v is None else v
        stats[side] = row
    from botcore.var_bets import is_goal_cancel, var_text
    events = []
    for ev in fx.get('events') or []:
        typ, det = ev.get('type') or '', ev.get('detail') or ''
        if typ == 'Goal' and det != 'Missed Penalty':
            kind = {'Own Goal': 'own_goal', 'Penalty': 'penalty'}.get(det, 'goal')
        elif typ == 'Goal':
            kind = 'missed_penalty'
        elif typ == 'Card' and 'Red' in det:
            kind = 'red'
        elif typ.lower() == 'var':
            # 'var' — гол отменён (на таймлайне зачёркивает гол), 'var_other' — остальные решения
            kind = 'var' if is_goal_cancel(ev) else 'var_other'
            det = var_text(ev)
        else:
            continue
        t = ev.get('time') or {}
        minute = f"{t.get('elapsed') or 0}" + (f"+{t['extra']}" if t.get('extra') else '')
        side = 'home' if (ev.get('team') or {}).get('id') == hid else 'away'
        events.append({'minute': minute, 'side': side, 'kind': kind,
                       'player': (ev.get('player') or {}).get('name') or '', 'detail': det})
    return {'stats': stats if len(stats) == 2 else None, 'events': events}


def _observe(fx):
    try:
        from botcore import pressure
        pressure.observe(fx)
    except Exception as e:
        logger.debug(f"live pressure: {e}")


def live_details(fid, request=None, now=None, ttl=LIVE_DETAILS_TTL):
    now = now if now is not None else time.time()
    hit = _details_cache.get(fid)
    if hit and now - hit[0] < ttl:
        return hit[1]
    if request is None:
        from botcore.football_api import football_api
        request = football_api._make_request
    data = request('/fixtures', {'id': fid}) or {}
    resp = data.get('response') or []
    out = parse_details(resp[0]) if resp else None
    if resp:
        _observe(resp[0])
    _details_cache[fid] = (now, out)
    if len(_details_cache) > 300:
        for k in sorted(_details_cache, key=lambda k: _details_cache[k][0])[:100]:
            _details_cache.pop(k, None)
    return out


def prime_details(fixtures, now=None):
    """Кладёт в кэш разобранные ответы /fixtures?ids=: enrich_live не будет спрашивать каждый матч отдельно."""
    now = now if now is not None else time.time()
    for f in fixtures or []:
        _details_cache[(f.get('fixture') or {}).get('id')] = (now, parse_details(f))
        _observe(f)


# ------------------------------------------------------------
# остальное
# ------------------------------------------------------------
def my_bets_by_fixture(fids):
    from botcore import my_bets
    fids = [int(f) for f in fids if f]
    if not fids:
        return {}
    out = {}
    with my_bets._conn() as c:
        q = (f"SELECT id, fixture_id, selection, odds, stake, bookmaker, result, profit, clv FROM my_bets"
             f" WHERE fixture_id IN ({','.join('?' * len(fids))}) ORDER BY id")
        for r in c.execute(q, fids):
            out.setdefault(r['fixture_id'], []).append(dict(r))
    return out


def pinnacle_line(fid, label):
    """Ряд линии Pinnacle до матча по исходу ставки (или П1). -> {label, points, first, last, change_pct} | None"""
    from botcore import line_watch
    h = line_watch.history(fid)
    if not h.get('available'):
        return None
    name = LINE_SERIES.get(_norm(label) or '', 'П1')
    s = h['series'].get(name) or h['series'].get('П1')
    if not s:
        return None
    if name not in h['series']:
        name = 'П1'
    vals = [v for v in s['values'] if v]
    if len(vals) < 2:
        return None
    return {'label': name, 'points': [{'odds': v} for v in vals], 'first': s['first'], 'last': s['last'],
            'change_pct': s['change_pct']}


def late85_flags(fids):
    from botcore import late85
    from botcore.app_tools import late85_odds_min
    thr = late85_odds_min()
    out = {}
    data = late85._load() or {}
    for fid in fids:
        r = data.get(str(fid))
        if not r or not r.get('signal') or not r.get('at85'):
            continue
        a = r['at85']
        out[fid] = {'value': bool(a.get('over') and a['over'] >= thr), 'over': a.get('over'), 'line': a.get('line'),
                    'threshold': thr, 'fav': r.get('fav'), 'fav_state': r.get('fav_state')}
    return out


def enrich_live(items, request=None, fetch_details=True):
    """Дополняет карточки /api/live. Меняет items на месте и возвращает их.
    fetch_details=False — события и статистика уже в items, API не спрашиваем."""
    fids = [m.get('fixture_id') for m in items if m.get('fixture_id')]
    try:
        mine = my_bets_by_fixture(fids)
    except Exception as e:
        logger.warning(f"live my_bets: {e}")
        mine = {}
    try:
        l85 = late85_flags(fids)
    except Exception as e:
        logger.warning(f"live late85: {e}")
        l85 = {}
    try:
        from botcore import live_probable
        lp = live_probable.cards_for(fids)
    except Exception as e:
        logger.warning(f"live probable: {e}")
        lp = {}
    details_left = MAX_DETAILS if fetch_details else 0
    for m in items:
        fid = m.get('fixture_id')
        score = m.get('score')
        hg = ag = None
        if score and ':' in str(score):
            try:
                hg, ag = (int(x) for x in str(score).split(':'))
            except ValueError:
                pass
        started = m.get('is_live') or m.get('is_final')
        label = (m.get('best_bet') or {}).get('label')
        sel = _norm(label) if label and label != '—' else None
        if started and hg is not None:
            m['bet_status'] = bet_status(sel, hg, ag, bool(m.get('is_final')))
        my = mine.get(fid) or []
        for b in my:
            if started and hg is not None:
                b['status'] = bet_status(b['selection'], hg, ag, bool(m.get('is_final')))
        m['my_bets'] = my
        if fid in l85:
            m['late85'] = l85[fid]
        if fid in lp:
            m['live_probable'] = lp[fid]
        if not m.get('sparkline'):
            try:
                pl = pinnacle_line(fid, label)
            except Exception as e:
                logger.debug(f"live pinnacle line {fid}: {e}")
                pl = None
            if pl:
                m['sparkline'] = pl['points']
                m['sparkline_label'] = f"{pl['label']} Pinnacle"
                m['sparkline_change'] = pl['change_pct']
                m['sparkline_source'] = 'pinnacle'
        if m.get('is_live') and fid and details_left > 0:
            details_left -= 1
            try:
                d = live_details(fid, request)
            except Exception as e:
                logger.debug(f"live details {fid}: {e}")
                d = None
            if d:
                m['stats'] = d['stats']
                m['events'] = d['events']
        if m.get('is_live') and fid:
            try:
                from botcore import pressure
                w = pressure.recent(fid)
            except Exception as e:
                logger.debug(f"live pressure {fid}: {e}")
                w = None
            if w:
                m['pressure'] = w
    return items
