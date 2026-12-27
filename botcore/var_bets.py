# -*- coding: utf-8 -*-
"""
Отмена гола по VAR: уведомление в Telegram и бумажные ставки ТБ/ТМ 1-го тайма (текущий счёт + 0.5).

Зачем: после отмены гола по VAR линия и игроки какое-то время «помнят» снятый гол
(пример: Dundee Utd — Kilmarnock, 16', БК держала 1:0 вместо 0:0). Проверяем на деле,
какая из сторон тотала после отмены даёт плюс.

Уведомление админу уходит по каждой отмене гола в любом матче и любом тайме (VAR_PUSH_ENABLED),
раньше запроса кэфов, чтобы не терять время. Ставки пишутся только по 1-му тайму.
Так же приходит уведомление о красной карточке в 1-м тайме (RED_PUSH_ENABLED), ставок по ней нет.

Что делает задача (каждые VAR_CHECK_SECONDS секунд, один запрос /fixtures?live=all — все матчи):
  1. находит отмену гола: только событие VAR («Goal cancelled», «Goal Disallowed - ...»).
     Откат счёта сам по себе не считается (API-Football иногда «мигает» счётом 0:1 ↔ 0:0):
     при откате бот запрашивает /fixtures/events и ставит, только если там есть VAR;
     если событие VAR придёт позже — ставка пишется тогда, с прежним счётом из отката;
  2. если отмена в первом тайме (статус 1H) — снимает лайв-кэфы (/odds/live) и записывает 2 ставки
     по 1 единице на тотал 1-го тайма, линия «голов сейчас + 0.5» (при 0:0 это ровно ТБ 0.5 / ТМ 0.5).
     Если кэфов сразу нет (линию часто закрывают на время VAR), пробует ещё ODDS_TRIES проходов
     (~2.5 мин). Ставка без кэфа считается по проходимости, но в ROI не входит;
  3. в перерыве (или позже, если матч уже ушёл из лайва) рассчитывает по счёту 1-го тайма.
Журнал уведомлений (data['log']): каждая найденная отмена гола (любой тайм) и красная 1-го тайма
с отметкой, ушло ли сообщение в Telegram. GET /api/var_pushes?days=7.
Одна запись на матч (ставим только в 1-м тайме); повторно одну отмену не записывает; старые отмены у впервые увиденного матча (после деплоя) пропускает.
Данные: var_bets.json на диске Render. Отчёт: GET /api/var_bets, вкладка «Бумага», по понедельникам в Telegram.
"""
import json
import os
from datetime import datetime, timedelta
from threading import Lock

from botcore.common import DATA_DIR, logger

__all__ = ['var_bets_job', 'is_goal_cancel', 'build_report', 'format_report',
           'send_weekly_report', 'set_path', 'MARKETS', 'push_log', 'half_of']

FRESH_MINUTES = 3        # у впервые увиденного матча берём только отмены за последние N минут
KEEP_HOURS = 6           # сколько хранить состояние лайв-матча после последнего появления
ODDS_TRIES = 6           # сколько проходов ждать лайв-кэфы после отмены (×30 с)
SETTLE_EVERY_MIN = 5     # как часто проверять итоги ушедших из лайва матчей
PUSH_TRIES = 3           # сколько проходов пытаться отправить уведомление
LOG_DAYS, LOG_MAX = 60, 2000   # журнал уведомлений: сколько дней и записей хранить
TARGET = 50              # отмен с кэфами до первых выводов
_FINISHED = ('FT', 'AET', 'PEN')
_DEAD = ('PST', 'CANC', 'ABD', 'AWD', 'WO')

# ключ -> (подпись, рынок в ответе _parse_live_odds, сторона)
MARKETS = {
    'h1_over': ('ТБ 1-й тайм', 'ou1h', 'over'),
    'h1_under': ('ТМ 1-й тайм', 'ou1h', 'under'),
}

_DETAIL_RU = {
    'goal cancelled': 'гол отменён',
    'goal disallowed - offside': 'офсайд',
    'goal disallowed - handball': 'игра рукой',
    'goal disallowed - foul': 'фол',
    'goal disallowed': 'гол отменён',
    'goal disallowed - video review': 'гол отменён',
}

# остальные решения VAR (в ставках не участвуют, только показ в карточке матча)
_OTHER_RU = {
    'goal confirmed': 'гол засчитан', 'penalty confirmed': 'пенальти назначен', 'penalty cancelled': 'пенальти отменён',
    'card upgrade': 'карточку заменили на красную', 'card upgrade confirmed': 'карточку заменили на красную',
    'red card cancelled': 'красная отменена', 'card reviewed': 'проверяли карточку',
}

_path = None
_lock = Lock()


def set_path(p):
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'var_bets.json')


def _load():
    try:
        with open(_file(), 'r', encoding='utf-8') as fh:
            d = json.load(fh)
    except Exception:
        d = {}
    d.setdefault('live', {})
    d.setdefault('bets', [])
    d.setdefault('log', [])
    d['bets'] = _clean(d['bets'])
    return d


def _clean(bets):
    """Убирает записи без события VAR (откат счёта, до 20.12.2026) и дубли: одна запись на матч."""
    out, seen = [], set()
    for b in bets:
        if ':drop:' in str(b.get('id')) or b.get('fixture_id') in seen:
            continue
        seen.add(b.get('fixture_id'))
        out.append(b)
    return out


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


def _ev_key(ev):
    t = ev.get('time') or {}
    return 'var:%s:%s:%s:%s' % (t.get('elapsed'), t.get('extra'),
                               (ev.get('team') or {}).get('id'), (ev.get('detail') or '').lower())


def detail_ru(det):
    d = (det or '').strip().lower()
    return _DETAIL_RU.get(d) or ('гол отменён' + (f' ({det})' if det else ''))


def var_text(ev):
    """Решение VAR по-русски для карточки матча."""
    det = str(ev.get('detail') or '').strip()
    return detail_ru(det) if is_goal_cancel(ev) else _OTHER_RU.get(det.lower()) or det or 'проверка'


def _take_odds(bet, odds, score):
    """Кэфы из разобранной лайв-линии на линию «голов сейчас + 0.5». -> True, если есть хоть один."""
    line = '%.1f' % (sum(score) + 0.5)
    got = {}
    for k, (_lbl, mk, side) in MARKETS.items():
        got[k] = (((odds or {}).get(mk) or {}).get(line) or {}).get(side)
    if any(got.values()):
        bet['line'], bet['score_at_odds'], bet['odds'] = line, list(score), got
        return True
    return False


def _push(bet):
    """Сигнал админу по стороне тотала, которую автомат включил (botcore/strategy_auto.py)."""
    from botcore import strategy_auto
    for k, (lbl, _mk, _side) in MARKETS.items():
        o = (bet.get('odds') or {}).get(k)
        if o:
            strategy_auto.push('var_' + k[len('h1_'):],
                               f"{bet['home']} – {bet['away']} {':'.join(map(str, bet['score_at_odds']))} "
                               f"({bet['minute']}')\n{lbl} {bet['line']} @ {o}")


def is_red_card(ev):
    """Прямая красная или вторая жёлтая."""
    det = (ev.get('detail') or '').lower()
    return (ev.get('type') or '').lower() == 'card' and ('red' in det or 'second yellow' in det)


def _minute(ev):
    t = ev.get('time') or {}
    return f"{t.get('elapsed') or '?'}{'+%s' % t['extra'] if t.get('extra') else ''}'"


def _match_lines(f, score, was=''):
    """Строки матча для уведомлений: команды и счёт с текущей минутой."""
    teams, st = f.get('teams') or {}, (f.get('fixture') or {}).get('status') or {}
    now_min = 'перерыв' if st.get('short') == 'HT' else f"{st.get('elapsed') or '?'}'"
    return [f"{(teams.get('home') or {}).get('name')} – {(teams.get('away') or {}).get('name')}",
            f"Счёт {score[0]}:{score[1]}{was}, сейчас {now_min}"]


def _league_line(f):
    lg = f.get('league') or {}
    return ', '.join(x for x in (lg.get('country'), lg.get('name')) if x)


def red_text(f, ev, score):
    """Текст уведомления о красной карточке."""
    who = ', '.join(x for x in ((ev.get('team') or {}).get('name'), (ev.get('player') or {}).get('name')) if x)
    second = 'second yellow' in (ev.get('detail') or '').lower()
    return '\n'.join(['🟥 Красная карточка в 1-м тайме' + (' (вторая жёлтая)' if second else ''),
                      *_match_lines(f, score), f"Удалён: {who or 'команда не указана'}, {_minute(ev)}", _league_line(f)])


def push_text(f, ev, prev, score):
    """Текст уведомления об отмене гола."""
    was = f" (было {prev[0]}:{prev[1]})" if prev and list(prev) != list(score) else ''
    why = detail_ru(ev.get('detail'))
    lines = ['🚫 VAR: гол отменён' + (f' ({why})' if why != 'гол отменён' else ''),
             *_match_lines(f, score, was)]
    team = (ev.get('team') or {}).get('name')
    if team:
        lines.append(f"Гол команды {team}, {_minute(ev)}")
    lines.append(_league_line(f))
    return '\n'.join(lines)


def _queue_push(rec, ev, text, kind='var', done=False):
    """Ставит уведомление в очередь матча. API иногда правит минуту, причину или игрока того же события:
    второе такое же событие той же команды в пределах 2 минут — это оно же (красные двух разных игроков — разные).
    done=True — только запомнить, не отправлять."""
    el, team = (ev.get('time') or {}).get('elapsed') or 0, (ev.get('team') or {}).get('id')
    player = (ev.get('player') or {}).get('id') if kind == 'red' else None
    for p in rec.setdefault('push', []):
        same = p.get('kind', 'var') == kind and p['team'] == team and abs(p['el'] - el) <= 2
        if same and (not player or not p.get('player') or p['player'] == player):
            p['player'] = p.get('player') or player
            return None
    new = {'kind': kind, 'el': el, 'team': team, 'player': player, 'text': text, 'tries': 0, 'ok': done}
    rec['push'].append(new)
    return new


def _queue_reds(rec, f, events, score, el, short):
    """Красные 1-го тайма. Старые карточки у впервые проверяемого матча (после деплоя) только запоминаем."""
    first = not rec.get('red_on')
    rec['red_on'] = True
    out = []
    if short not in ('1H', 'HT'):
        return out
    for ev in events or []:
        ev_min = (ev.get('time') or {}).get('elapsed') or 0
        if is_red_card(ev) and ev_min <= 45:
            old = first and el - ev_min > FRESH_MINUTES
            p = _queue_push(rec, ev, red_text(f, ev, score), 'red', done=old)
            if p and not old:
                out.append((p, ev))
    return out


def _send_pushes(rec, log_by_id=None, now=None):
    from botcore import app_tools
    for p in rec.get('push') or []:
        if p['ok'] or p['tries'] >= PUSH_TRIES:
            continue
        p['tries'] += 1
        try:
            p['ok'] = bool(app_tools.notify_admin_plain(p['text']))
        except Exception as e:
            logger.warning(f"live push: {e}")
        entry = (log_by_id or {}).get(p.get('log_id'))
        if entry is not None:
            entry['tries'] = p['tries']
            if p['ok']:
                entry['sent'] = True
                entry['sent_at'] = (now or datetime.utcnow()).isoformat(timespec='seconds')


def _log_entry(f, ev, kind, score, prev, now):
    """Запись журнала уведомлений: что нашли, в каком тайме и ушло ли сообщение."""
    teams, lg = f.get('teams') or {}, f.get('league') or {}
    st = (f.get('fixture') or {}).get('status') or {}
    fid = str((f.get('fixture') or {}).get('id'))
    t = ev.get('time') or {}
    return {
        'id': '%s:%s:%s:%s' % (fid, kind, t.get('elapsed'), now.strftime('%H%M%S')),
        'at': now.isoformat(timespec='seconds'), 'kind': kind, 'fixture_id': fid,
        'home': (teams.get('home') or {}).get('name'), 'away': (teams.get('away') or {}).get('name'),
        'league': _league_line(f), 'league_id': lg.get('id'),
        'status': st.get('short'), 'half': half_of(st.get('short'), t.get('elapsed')),
        'minute': _minute(ev), 'detail': ev.get('detail'),
        'team': (ev.get('team') or {}).get('name'), 'player': (ev.get('player') or {}).get('name'),
        'score': list(score), 'prev': list(prev) if prev else None,
        'sent': False, 'sent_at': None, 'tries': 0,
    }


def half_of(short, minute):
    """'1' / '2' / 'ET' — тайм события по его минуте (добавленное время 45+N и 90+N остаётся в своём тайме)."""
    m = minute or 0
    if m > 90 or (short in ('ET', 'BT', 'P') and m > 45):
        return 'ET'
    return '2' if m > 45 else '1'


def push_log(days=7):
    """Журнал уведомлений (отмены голов и красные) за N дней, новые сверху, + сводка."""
    since = (datetime.utcnow() - timedelta(days=days)).isoformat(timespec='seconds')
    items = [e for e in _load()['log'] if (e.get('at') or '') >= since]
    items.sort(key=lambda e: e.get('at') or '', reverse=True)
    summary = {}
    for e in items:
        k = '%s_%s' % (e['kind'], e.get('half'))
        s = summary.setdefault(k, {'found': 0, 'sent': 0})
        s['found'] += 1
        s['sent'] += 1 if e.get('sent') else 0
    return {'days': days, 'n': len(items), 'summary': summary, 'items': items}


def _new_bet(f, ev, prev, score, el, now):
    teams = f.get('teams') or {}
    lg = f.get('league') or {}
    fid = str((f.get('fixture') or {}).get('id'))
    t = (ev or {}).get('time') or {}
    return {
        'id': '%s:%s' % (fid, _ev_key(ev) if ev else 'drop:%s' % el),
        'fixture_id': fid,
        'home': (teams.get('home') or {}).get('name'), 'away': (teams.get('away') or {}).get('name'),
        'league': ', '.join(x for x in (lg.get('country'), lg.get('name')) if x),
        'league_id': lg.get('id'),
        'at': now.isoformat(timespec='seconds'), 'date': now.strftime('%Y-%m-%d'),
        'minute': t.get('elapsed') or el, 'extra': t.get('extra'),
        'team': ((ev or {}).get('team') or {}).get('name'),
        'detail': detail_ru((ev or {}).get('detail')) if ev else 'счёт откатили',
        'score': list(score), 'prev': list(prev) if prev else None,
        'line': '%.1f' % (sum(score) + 0.5), 'odds': None, 'odds_tries': 0,
        'ft': None, 'ht': None, 'status': 'pending',
    }


def _settle(bet, ft, ht):
    bet['ft'], bet['ht'] = ft, ht
    bet['status'] = 'settled'


def bet_results(bet):
    """{ключ рынка: 'won'/'lost'/None} по итогу матча."""
    out = {}
    line = float(bet.get('line') or 0.5)
    for k, (_lbl, mk, side) in MARKETS.items():
        sc = bet.get('ht')
        if bet.get('status') != 'settled' or not isinstance(sc, list) or sc[0] is None:
            out[k] = None
            continue
        over = sum(sc) > line
        out[k] = 'won' if over == (side == 'over') else 'lost'
    return out


def var_bets_job(request=None, parse_live=None, now=None):
    """Один проход. request/parse_live подменяются в тестах. -> число новых отмен со ставками."""
    request = request or _api()
    if parse_live is None:
        from botcore.ht_stats import _parse_live_odds as parse_live
    from app.config import Config
    from botcore import strategy_auto
    push_on = getattr(Config, 'VAR_PUSH_ENABLED', True)
    red_on = getattr(Config, 'RED_PUSH_ENABLED', True)
    now = now or datetime.utcnow()
    data = _load()
    live_state, bets = data['live'], data['bets']
    by_id = {b['id']: b for b in bets}
    log = data['log']
    log_by_id = {e['id']: e for e in log}
    placed = 0

    def add_log(p, f, ev, kind, score, prev):
        e = _log_entry(f, ev, kind, score, prev, now)
        while e['id'] in log_by_id:
            e['id'] += '+'
        p['log_id'] = e['id']
        log.append(e)
        log_by_id[e['id']] = e

    def fetch_odds(fid):
        try:
            return parse_live(request('/odds/live', {'fixture': fid}))[0]
        except Exception as e:
            logger.warning(f"var_bets odds {fid}: {e}")
            return None

    live = request('/fixtures', {'live': 'all'})
    if live is None:
        return 0
    live_by_fid = {}
    for f in live.get('response') or []:
        fx = f.get('fixture') or {}
        fid = str(fx.get('id'))
        live_by_fid[fid] = f
        g = f.get('goals') or {}
        if g.get('home') is None or g.get('away') is None:
            continue
        score = [int(g['home']), int(g['away'])]
        st = fx.get('status') or {}
        el, short = st.get('elapsed') or 0, st.get('short')
        rec = live_state.get(fid)
        first = rec is None
        if first:
            rec = live_state[fid] = {'score': score, 'sent': []}
        rec['seen'] = now.isoformat(timespec='seconds')
        seen_keys = set(rec.get('sent') or [])
        events = f.get('events')

        found = []   # (событие или None, прежний счёт или None)
        prev = rec.get('score') or score
        if not first and (score[0] < prev[0] or score[1] < prev[1]):
            evs = events
            if not any(is_goal_cancel(e) for e in (evs or [])):
                det = request('/fixtures/events', {'fixture': fid})
                evs = (det or {}).get('response') or evs or []
            cancels = [e for e in evs or [] if is_goal_cancel(e)]
            ev = cancels[-1] if cancels else None
            if ev is not None:
                if _ev_key(ev) not in seen_keys:
                    found.append((ev, prev))
                seen_keys.add(_ev_key(ev))
            else:
                rec['drop_el'], rec['drop_prev'] = el, prev     # ждём событие VAR; без него не ставим
            events = evs

        for ev in events or []:
            if not is_goal_cancel(ev):
                continue
            k = _ev_key(ev)
            if k in seen_keys:
                continue
            seen_keys.add(k)
            ev_min = ((ev.get('time') or {}).get('elapsed')) or 0
            if first and el - ev_min > FRESH_MINUTES:
                continue
            p = None
            if rec.get('drop_el') is not None and abs(ev_min - rec['drop_el']) <= 5:
                rec.pop('drop_el', None)
                p = rec.pop('drop_prev', None)
            found.append((ev, p))

        if push_on:
            for ev, p in found:
                q = _queue_push(rec, ev, push_text(f, ev, p, score))
                if q:
                    add_log(q, f, ev, 'var', score, p)
        if red_on:
            for q, ev in _queue_reds(rec, f, events, score, el, short):
                add_log(q, f, ev, 'red', score, None)
        _send_pushes(rec, log_by_id, now)

        for ev, p in found:
            if short != '1H':
                continue          # ставим только на отмены в первом тайме
            if ev is None or any(b['fixture_id'] == fid for b in bets):
                continue          # только с событием VAR и одна запись на матч
            if all(strategy_auto.mode(k) == 'off' for k in ('var_over', 'var_under')):
                continue
            bet = _new_bet(f, ev, p, score, el, now)
            if bet['id'] in by_id:
                continue
            bet['odds_tries'] = 1
            if _take_odds(bet, fetch_odds(fid), score):
                _push(bet)
            bets.append(bet)
            by_id[bet['id']] = bet
            placed += 1
            logger.info(f"🚫 VAR-ставки: {bet['home']}–{bet['away']} {bet['minute']}' {score[0]}:{score[1]} "
                        f"линия {bet['line']} кэфы {bet['odds']}")
        rec['score'] = score
        rec['sent'] = sorted(seen_keys)

    # кэфы не пришли сразу — пробуем ещё несколько проходов, пока матч в 1-м тайме
    for b in bets:
        if b['status'] == 'pending' and b.get('odds') is None and b.get('odds_tries', 0) < ODDS_TRIES:
            f = live_by_fid.get(b['fixture_id'])
            st = ((f or {}).get('fixture') or {}).get('status') or {}
            if not f or st.get('short') != '1H':
                b['odds_tries'] = ODDS_TRIES
                continue
            b['odds_tries'] += 1
            g = f.get('goals') or {}
            sc = [int(g.get('home') or 0), int(g.get('away') or 0)]
            if sum(sc) == sum(b['score']):        # после нового гола линия уже другая
                if _take_odds(b, fetch_odds(b['fixture_id']), sc):
                    b['odds_minute'] = st.get('elapsed')
                    _push(b)
            else:
                b['odds_tries'] = ODDS_TRIES

    # 1-й тайм кончился — рассчитываем сразу по счёту перерыва из лайва
    for b in bets:
        f = live_by_fid.get(b['fixture_id'])
        if b['status'] != 'pending' or not f:
            continue
        short = ((f.get('fixture') or {}).get('status') or {}).get('short')
        ht = ((f.get('score') or {}).get('halftime')) or {}
        if short in ('HT', '2H', 'ET', 'BT', 'P') and ht.get('home') is not None and ht.get('away') is not None:
            _settle(b, None, [ht['home'], ht['away']])

    # итоги: раз в SETTLE_EVERY_MIN минут по матчам, которых уже нет в лайве
    last = data.get('last_settle') or ''
    if last < (now - timedelta(minutes=SETTLE_EVERY_MIN)).isoformat(timespec='seconds'):
        data['last_settle'] = now.isoformat(timespec='seconds')
        pend = sorted({b['fixture_id'] for b in bets
                       if b['status'] == 'pending' and b['fixture_id'] not in live_by_fid})[:20]
        if pend:
            res = request('/fixtures', {'ids': '-'.join(pend)})
            for f in (res or {}).get('response') or []:
                fid = str((f.get('fixture') or {}).get('id'))
                short = ((f.get('fixture') or {}).get('status') or {}).get('short')
                g = f.get('goals') or {}
                ht = ((f.get('score') or {}).get('halftime')) or {}
                for b in bets:
                    if b['fixture_id'] != fid or b['status'] != 'pending':
                        continue
                    ht_ok = ht.get('home') is not None and ht.get('away') is not None
                    if ht_ok and short not in _DEAD and short not in ('NS', 'TBD', '1H'):
                        _settle(b, [g['home'], g['away']], [ht.get('home'), ht.get('away')])
                    elif short in _DEAD:
                        b['status'] = 'void'

    cutoff = (now - timedelta(hours=KEEP_HOURS)).isoformat(timespec='seconds')
    for fid in [k for k, v in live_state.items() if (v.get('seen') or '') < cutoff]:
        live_state.pop(fid, None)
    log_cut = (now - timedelta(days=LOG_DAYS)).isoformat(timespec='seconds')
    data['log'] = [e for e in log if (e.get('at') or '') >= log_cut][-LOG_MAX:]
    try:
        _save(data)
    except Exception as e:
        logger.warning(f"var_bets save: {e}")
    return placed


def build_report(days=60, now=None):
    now = now or datetime.utcnow()
    since = (now - timedelta(days=days)).strftime('%Y-%m-%d')
    rows = [b for b in _load()['bets'] if b.get('date', '') >= since]
    settled = [b for b in rows if b['status'] == 'settled']
    markets = {}
    for k, (lbl, _mk, _side) in MARKETS.items():
        n = wins = priced = 0
        pnl = odds_sum = 0.0
        for b in settled:
            r = bet_results(b).get(k)
            if r is None:
                continue
            n += 1
            wins += r == 'won'
            o = (b.get('odds') or {}).get(k)
            if o:
                priced += 1
                odds_sum += o
                pnl += (o - 1) if r == 'won' else -1
        markets[k] = {
            'label': lbl, 'n': n, 'wins': wins,
            'hit_rate': round(wins / n * 100, 1) if n else None,
            'priced': priced, 'avg_odds': round(odds_sum / priced, 2) if priced else None,
            'profit': round(pnl, 2), 'roi': round(pnl / priced * 100, 1) if priced else None,
        }
    recent = []
    for b in sorted(rows, key=lambda x: x.get('at') or '', reverse=True)[:20]:
        recent.append({
            'home': b.get('home'), 'away': b.get('away'), 'league': b.get('league'),
            'at': b.get('at'), 'minute': b.get('minute'), 'detail': b.get('detail'),
            'score': b.get('score'), 'prev': b.get('prev'), 'line': b.get('line'),
            'odds': b.get('odds') or {}, 'ft': b.get('ft'), 'ht': b.get('ht'),
            'status': b['status'], 'results': bet_results(b),
        })
    return {
        'days': days, 'target': TARGET, 'markets': markets, 'recent': recent,
        'n': len(settled), 'n_priced': sum(1 for b in settled if b.get('odds')),
        'pending': sum(1 for b in rows if b['status'] == 'pending'),
    }


def format_report(rep):
    lines = [f"🚫 Отмена гола в 1-м тайме → ТБ/ТМ 1-го тайма (голов сейчас + 0.5), {rep['days']} дн.",
             f"Отмен рассчитано: {rep['n']} (с кэфами {rep['n_priced']}), ждут итога {rep['pending']}"]
    for m in rep['markets'].values():
        if not m['n']:
            lines.append(f"• {m['label']}: пока нет")
            continue
        s = f"• {m['label']}: зашло {m['wins']}/{m['n']} ({m['hit_rate']:.0f}%)"
        if m['priced']:
            s += f", кэф {m['avg_odds']:.2f}, ROI {m['roi']:+.1f}% ({m['profit']:+.2f} ед.)"
        lines.append(s)
    if rep['n_priced'] < TARGET:
        lines.append(f"Выводы рано: нужно {TARGET}+ отмен с кэфами.")
    return '\n'.join(lines)


def send_weekly_report():
    from botcore import ops_digest
    rep = build_report(60)
    if not rep['n'] and not rep['pending']:
        return False
    text = format_report(rep)
    try:
        from botcore import app_tools
        app_tools.add_review(text, kind='report', title='Отмена гола: ТБ/ТМ')
    except Exception:
        pass
    ok, err = ops_digest.send_admin_message(text)
    if not ok:
        logger.warning(f"var_bets report: {err}")
    return ok
