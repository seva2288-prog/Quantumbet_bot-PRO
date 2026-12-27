# -*- coding: utf-8 -*-
"""
«Лишний гол на табло»: гол команды А отменили по VAR, потом забила команда Б.

Зачем: в Fonbet после отмены гола табло иногда не убирает снятый гол (Dundee Utd — Kilmarnock 19.12,
Crawley — Gillingham 26.12, Rangers — Falkirk 28.11). Если после этого забивает соперник, на табло висит
«настоящий счёт + 1 гол А». Бот табло Фонбета не видит, поэтому сигнал говорит «проверь табло».

Что делает (вызывается из var_bets_job на каждом проходе по лайв-матчу, без лишних запросов):
  1. запоминает отмену гола команды А и счёт после неё;
  2. если следующим забила команда Б (А до этого не забивала) — шлёт админу в Telegram матч, минуту,
     настоящий счёт и счёт «с лишним голом А», и пишет бумажную запись с лайв-кэфами (1X2 и ТБ «ещё гол»);
     один сигнал на матч, только до 88-й минуты;
  3. после матча (один запрос /fixtures?ids на пачку, раз в SETTLE_EVERY_MIN) отмечает: был ли счёт
     «с лишним голом» по ходу (следующий гол за А), стал ли он итоговым, забила ли А ещё, зашёл ли ТБ.

История (37 тыс. матчей, 993 таких случая, backtest/var_phantom): итоговый счёт «с лишним голом» 17.2%
против 16.1% в похожих матчах без отмены, на точном счёте с маржой ~20% это минус. Поэтому только бумага.
Данные: phantom_score.json на диске Render. Отчёт: GET /api/phantom_score и в понедельничном отчёте VAR.
"""
import json
import os
from datetime import datetime, timedelta
from threading import Lock

from botcore.common import DATA_DIR, logger

__all__ = ['on_live', 'settle', 'build_report', 'format_report', 'set_path']

LAST_MINUTE = 88          # позже сигнал не шлём: ставку уже не сделать
SETTLE_EVERY_MIN = 5
KEEP_DAYS = 120
TARGET = 50
_FINISHED = ('FT', 'AET', 'PEN')
_DEAD = ('PST', 'CANC', 'ABD', 'AWD', 'WO')

_path = None
_lock = Lock()


def set_path(p):
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'phantom_score.json')


def _load():
    try:
        with open(_file(), 'r', encoding='utf-8') as fh:
            d = json.load(fh)
    except Exception:
        d = {}
    d.setdefault('signals', [])
    return d


def _save(d):
    with _lock:
        tmp = _file() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(tmp, _file())


def _side(f, ev):
    team_id = (ev.get('team') or {}).get('id')
    teams = f.get('teams') or {}
    if team_id == (teams.get('home') or {}).get('id'):
        return 0
    if team_id == (teams.get('away') or {}).get('id'):
        return 1
    return None


def _fmt(sc):
    return f'{sc[0]}:{sc[1]}'


def _ev_min(ev):
    t = ev.get('time') or {}
    return f"{t.get('elapsed') or '?'}{'+%s' % t['extra'] if t.get('extra') else ''}'"


def push_text(f, ph, score, el, odds_line):
    teams = f.get('teams') or {}
    names = [(teams.get('home') or {}).get('name'), (teams.get('away') or {}).get('name')]
    a, b = ph['side'], 1 - ph['side']
    phantom = list(score)
    phantom[a] += 1
    lg = f.get('league') or {}
    lines = ['👻 Проверь табло Фонбета',
             f'{names[0]} – {names[1]}',
             f"Гол {names[a]} отменили ({ph['cancel_min']}), потом забил {names[b]} ({el}')",
             f'Настоящий счёт {_fmt(score)}, сейчас {el}\'',
             f'Если Фонбет не убрал отменённый гол, на табло {_fmt(phantom)}']
    if odds_line:
        lines.append(odds_line)
    lines.append(', '.join(x for x in (lg.get('country'), lg.get('name')) if x))
    return '\n'.join(lines)


def _odds_at(odds, score):
    """Кэфы из разобранной лайв-линии: 1X2 и тотал «голов сейчас + 0.5» (ТБ = ещё хотя бы один гол)."""
    odds = odds or {}
    line = '%.1f' % (sum(score) + 0.5)
    ou = (odds.get('ou') or {}).get(line) or {}
    got = {'1': (odds.get('1x2') or {}).get('1'), 'X': (odds.get('1x2') or {}).get('X'),
           '2': (odds.get('1x2') or {}).get('2'), 'over': ou.get('over'), 'under': ou.get('under')}
    return line, {k: v for k, v in got.items() if v}


def _odds_text(line, got):
    parts = [f'{k} {got[k]}' for k in ('1', 'X', '2') if got.get(k)]
    if got.get('over'):
        parts.append(f'ТБ {line} {got["over"]}')
    return ('Кэфы (API): ' + ', '.join(parts)) if parts else ''


def on_live(rec, f, found, score, el, short, now, fetch_odds, push_on=True):
    """Один лайв-матч на проходе var_bets_job. rec — его состояние, found — новые отмены [(событие, счёт до)].
    -> True, если записан новый сигнал."""
    ph = rec.get('ph')
    for ev, _prev in found:
        if ev is None or (ph and ph.get('signal')):
            continue
        side = _side(f, ev)
        if side is None:
            continue
        ph = rec['ph'] = {'side': side, 'cancel_min': _ev_min(ev), 'base': list(score), 'signal': False}
    if not ph or ph.get('signal') or ph.get('broken'):
        return False
    a, b = ph['side'], 1 - ph['side']
    base = ph['base']
    if score[a] < base[a] or score[b] < base[b]:     # API убрал гол позже события VAR
        ph['base'] = base = list(score)
        return False
    if score[a] > base[a]:
        ph['broken'] = True                          # первой после отмены забила сама А
        return False
    if score[b] <= base[b]:
        return False
    # первой после отмены забила Б
    ph['signal'] = True
    if short not in ('1H', '2H') or (el or 0) > LAST_MINUTE or score[b] - base[b] > 1:
        return False
    fid = str((f.get('fixture') or {}).get('id'))
    data = _load()
    if any(s['fixture_id'] == fid for s in data['signals']):
        return False
    line, got = _odds_at(fetch_odds(fid) if fetch_odds else None, score)
    teams, lg = f.get('teams') or {}, f.get('league') or {}
    phantom = list(score)
    phantom[a] += 1
    sig = {
        'fixture_id': fid, 'at': now.isoformat(timespec='seconds'), 'date': now.strftime('%Y-%m-%d'),
        'home': (teams.get('home') or {}).get('name'), 'away': (teams.get('away') or {}).get('name'),
        'league': ', '.join(x for x in (lg.get('country'), lg.get('name')) if x),
        'side': a, 'cancel_min': ph['cancel_min'], 'minute': el, 'half': short,
        'score': list(score), 'phantom': phantom, 'line': line, 'odds': got,
        'status': 'pending', 'ft': None,
    }
    text = push_text(f, ph, score, el, _odds_text(line, got))
    sig['pushed'] = False
    if push_on:
        try:
            from botcore import app_tools
            sig['pushed'] = bool(app_tools.notify_admin_plain(text))
        except Exception as e:
            logger.warning(f'phantom push: {e}')
    data['signals'].append(sig)
    _save(data)
    logger.info(f"👻 Лишний гол: {sig['home']}–{sig['away']} {el}' {_fmt(score)} -> табло {_fmt(phantom)}")
    return True


def _goal_sides(f):
    """Голы матча по порядку: 0 — хозяева, 1 — гости (без незабитых пенальти и серии)."""
    home = ((f.get('teams') or {}).get('home') or {}).get('id')
    out = []
    for ev in f.get('events') or []:
        if (ev.get('type') or '').lower() != 'goal':
            continue
        det = (ev.get('detail') or '').lower()
        if 'missed' in det or (ev.get('comments') or '') == 'Penalty Shootout':
            continue
        out.append(0 if (ev.get('team') or {}).get('id') == home else 1)
    return out


def outcome(sig, ft, goals=None):
    """Итоги сигнала по счёту матча и (если есть) порядку голов."""
    a = sig['side']
    sc, ph = sig['score'], sig['phantom']
    res = {'final_is_phantom': list(ft) == list(ph), 'a_scored': ft[a] > sc[a],
           'over': sum(ft) > float(sig.get('line') or sum(sc) + 0.5)}
    n = sum(sc)
    if goals is not None and len(goals) == sum(ft) and len(goals) >= n:
        res['reached'] = len(goals) > n and goals[n] == a
    else:
        res['reached'] = None if ft[a] > sc[a] and ft[1 - a] > sc[1 - a] else ft[a] > sc[a]
    return res


def settle(request, now, live_ids=()):
    """Рассчитывает сигналы ушедших из лайва матчей (раз в SETTLE_EVERY_MIN)."""
    data = _load()
    last = data.get('last_settle') or ''
    if last >= (now - timedelta(minutes=SETTLE_EVERY_MIN)).isoformat(timespec='seconds'):
        return 0
    data['last_settle'] = now.isoformat(timespec='seconds')
    pend = sorted({s['fixture_id'] for s in data['signals']
                   if s['status'] == 'pending' and s['fixture_id'] not in live_ids})[:20]
    done = 0
    if pend:
        res = request('/fixtures', {'ids': '-'.join(pend)})
        for f in (res or {}).get('response') or []:
            fid = str((f.get('fixture') or {}).get('id'))
            short = ((f.get('fixture') or {}).get('status') or {}).get('short')
            g = f.get('goals') or {}
            for s in data['signals']:
                if s['fixture_id'] != fid or s['status'] != 'pending':
                    continue
                if short in _FINISHED and g.get('home') is not None:
                    s['ft'] = [g['home'], g['away']]
                    s['result'] = outcome(s, s['ft'], _goal_sides(f))
                    s['status'] = 'settled'
                    done += 1
                elif short in _DEAD:
                    s['status'] = 'void'
    cutoff = (now - timedelta(days=KEEP_DAYS)).strftime('%Y-%m-%d')
    data['signals'] = [s for s in data['signals'] if s.get('date', '') >= cutoff]
    _save(data)
    return done


def build_report(days=60, now=None):
    now = now or datetime.utcnow()
    since = (now - timedelta(days=days)).strftime('%Y-%m-%d')
    rows = [s for s in _load()['signals'] if s.get('date', '') >= since]
    st = [s for s in rows if s['status'] == 'settled']

    def share(key):
        vals = [s['result'][key] for s in st if s.get('result', {}).get(key) is not None]
        return {'n': len(vals), 'yes': sum(vals), 'pct': round(sum(vals) / len(vals) * 100, 1) if vals else None}

    over = [s for s in st if (s.get('odds') or {}).get('over')]
    pnl = sum((s['odds']['over'] - 1) if s['result']['over'] else -1 for s in over)
    return {
        'days': days, 'target': TARGET, 'n': len(st),
        'pending': sum(1 for s in rows if s['status'] == 'pending'),
        'reached': share('reached'), 'final_is_phantom': share('final_is_phantom'),
        'a_scored': share('a_scored'), 'over': share('over'),
        'over_priced': len(over), 'over_roi': round(pnl / len(over) * 100, 1) if over else None,
        'recent': sorted(rows, key=lambda s: s.get('at') or '', reverse=True)[:20],
    }


def format_report(rep):
    lines = [f"👻 Лишний гол на табло (отмена у А, потом гол Б), {rep['days']} дн.",
             f"Сигналов рассчитано: {rep['n']}, ждут итога {rep['pending']}"]
    if not rep['n']:
        return '\n'.join(lines)
    for key, lbl in (('reached', 'Счёт «с лишним голом» был по ходу'),
                     ('final_is_phantom', 'Матч закончился этим счётом'),
                     ('a_scored', 'Команда А забила ещё')):
        r = rep[key]
        if r['n']:
            lines.append(f"• {lbl}: {r['yes']}/{r['n']} ({r['pct']:.0f}%)")
    if rep['over_priced']:
        lines.append(f"• ТБ «ещё гол»: зашло {rep['over']['yes']}/{rep['over']['n']}, "
                     f"ROI по кэфам API {rep['over_roi']:+.1f}% ({rep['over_priced']} с кэфами)")
    if rep['n'] < TARGET:
        lines.append(f'Выводы рано: нужно {TARGET}+ сигналов.')
    return '\n'.join(lines)
