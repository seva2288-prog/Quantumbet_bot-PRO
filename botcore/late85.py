# -*- coding: utf-8 -*-
"""
Бумажный трекинг «поздний гол после 85'» — без ставок.

Бэктест (22 789 матчей, 16 лиг, 22/23–25/26; project files backtest/late_goals/):
если фаворит по Pinnacle (≥ 65% на победу) НЕ ведёт к 85', гол после 85' был в 42% матчей
(50% в отложенном сезоне 25/26), справедливый кэф 2.0–2.4. Исторических лайв-кэфов нет,
поэтому здесь бот 2–3 недели записывает реальный лайв-кэф на «ТБ (текущий счёт + 0.5)» на 85'.

Что делает задача (каждые 2 минуты, один запрос /fixtures?live на все лиги):
  1. впервые увидев матч, запоминает предматчевую вероятность 1X2 (Pinnacle без маржи / консенсус);
  2. на 83'–87' второго тайма один раз снимает лайв-кэфы (/odds/live) и счёт;
  3. после финального свистка дописывает итог.
Записываются все матчи, не только сигнальные: контрольная группа нужна для сравнения.
Данные: late85.json на диске Render. Отчёт: GET /api/admin/late85, в Telegram по понедельникам.
"""
import json
import os
from datetime import datetime, timedelta
from threading import Lock

from app.config import Config
from botcore import market
from botcore.common import DATA_DIR, logger

__all__ = ['late85_job', 'build_report', 'format_report', 'send_weekly_report', 'set_path']

FAV_MIN = 0.65              # фаворит: предматчевая вероятность победы от 65%
SNAP_MIN, SNAP_MAX = 83, 87  # окно снимка во 2-м тайме
_FINISHED = ('FT', 'AET', 'PEN')
_DEAD = ('PST', 'CANC', 'ABD', 'AWD', 'WO')

_path = None
_lock = Lock()


def set_path(p):
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'late85.json')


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


def league_ids():
    ids = set(getattr(Config, 'MARKET_LEAGUE_IDS', None) or [])
    ids |= set(getattr(Config, 'LINE_MOVEMENT_LEAGUE_IDS', None) or [])
    return sorted(int(x) for x in ids)


def _api():
    from botcore.football_api import football_api
    return football_api._make_request


def _pre_probs(fid, request):
    """Предматчевые вероятности 1X2 без маржи -> {'home','draw','away','source'} или None."""
    data = request('/odds', {'fixture': fid})
    books = []
    for item in (data or {}).get('response') or []:
        books.extend(item.get('bookmakers') or [])
    if not books:
        return None
    from botcore.football_api import football_api
    fair = market.fair_probabilities(football_api._extract_best_odds(books)).get('1x2')
    if not fair:
        return None
    p = fair['probs']
    return {'home': round(p['home'], 4), 'draw': round(p['draw'], 4),
            'away': round(p['away'], 4), 'source': fair['source']}


def _live_probs(odds):
    """Запасной вариант: 1X2 из лайв-линии в первые минуты матча."""
    o = (odds or {}).get('1x2') or {}
    p = market.devig([o.get('1'), o.get('X'), o.get('2')])
    if not p:
        return None
    return {'home': round(p[0], 4), 'draw': round(p[1], 4), 'away': round(p[2], 4), 'source': 'live≤15'}


def fav_state(pre, score):
    """-> (сторона фаворита 'home'/'away' или None, 'leads'/'level'/'trails' или None)."""
    if not pre:
        return None, None
    side = 'home' if pre['home'] >= pre['away'] else 'away'
    if pre[side] < FAV_MIN:
        return None, None
    h, a = score
    d = (h - a) if side == 'home' else (a - h)
    return side, ('leads' if d > 0 else 'level' if d == 0 else 'trails')


def late85_job(request=None, parse_live=None, pre_fetch=None, now=None):
    """Один проход. request/parse_live/pre_fetch подменяются в тестах. -> число новых снимков на 85'."""
    from botcore import strategy_auto
    request = request or _api()
    if parse_live is None:
        from botcore.ht_stats import _parse_live_odds as parse_live
    pre_fetch = pre_fetch or (lambda fid: _pre_probs(fid, request))
    now = now or datetime.utcnow()
    data = _load()
    changed, snaps = False, 0

    live = request('/fixtures', {'live': '-'.join(str(x) for x in league_ids())})
    for f in (live or {}).get('response') or []:
        fx = f.get('fixture') or {}
        fid = str(fx.get('id'))
        st = fx.get('status') or {}
        short, el = st.get('short'), st.get('elapsed')
        g = f.get('goals') or {}
        if el is None or g.get('home') is None:
            continue
        rec = data.get(fid)
        if rec is None:
            t = f.get('teams') or {}
            rec = data[fid] = {
                'league': (f.get('league') or {}).get('id'),
                'home': (t.get('home') or {}).get('name'), 'away': (t.get('away') or {}).get('name'),
                'date': now.strftime('%Y-%m-%d'), 'seen': now.isoformat(timespec='minutes'),
                'pre': None, 'pre_tries': 0, 'at85': None, 'ft': None,
            }
            changed = True
        if rec['pre'] is None and rec.get('pre_tries', 0) < 2:
            rec['pre_tries'] = rec.get('pre_tries', 0) + 1
            try:
                rec['pre'] = pre_fetch(fid)
            except Exception as e:
                logger.warning(f"late85 pre odds {fid}: {e}")
            if rec['pre'] is None and short == '1H' and el <= 15:
                rec['pre'] = _live_probs(parse_live(request('/odds/live', {'fixture': fid}))[0])
            changed = True
        if short == '2H' and SNAP_MIN <= el <= SNAP_MAX and rec.get('at85') is None:
            odds, _ = parse_live(request('/odds/live', {'fixture': fid}))
            score = [g['home'], g['away']]
            line = '%.1f' % (sum(score) + 0.5)
            side, state = fav_state(rec.get('pre'), score)
            rec['at85'] = {'min': el, 'score': score, 'line': line,
                           'over': ((odds.get('ou') or {}).get(line) or {}).get('over'),
                           'ou': odds.get('ou') or {}, '1x2': odds.get('1x2') or {}}
            rec['fav'], rec['fav_state'] = side, state
            rec['signal'] = bool(side) and state != 'leads'
            rec['at85_at'] = now.isoformat(timespec='minutes')
            changed, snaps = True, snaps + 1
            if rec['signal'] and getattr(Config, 'LATE85_ALERTS_ENABLED', True) \
                    and strategy_auto.mode('late85') == 'real':
                try:
                    from botcore import app_tools
                    app_tools.notify_admin_plain(app_tools.late85_signal_text(rec))
                except Exception as e:
                    logger.warning(f"late85 alert: {e}")
            logger.info(f"⏱ late85: {rec['home']}–{rec['away']} {score} {el}' ТБ{line} @ {rec['at85']['over']}"
                        f"{' СИГНАЛ' if rec['signal'] else ''}")
        if short in _FINISHED and rec.get('at85') and rec.get('ft') is None:
            rec['ft'] = [g['home'], g['away']]
            changed = True

    # итог для матчей, которые уже пропали из live; мусор без снимка на 85' чистим через 2 дня
    pend = [fid for fid, r in data.items() if r.get('at85') and r.get('ft') is None][:20]
    if pend:
        b = request('/fixtures', {'ids': '-'.join(pend)})
        for f in (b or {}).get('response') or []:
            fid = str((f.get('fixture') or {}).get('id'))
            short = ((f.get('fixture') or {}).get('status') or {}).get('short')
            g = f.get('goals') or {}
            if fid in data and short in _FINISHED and g.get('home') is not None:
                data[fid]['ft'] = [g['home'], g['away']]
                changed = True
            elif fid in data and short in _DEAD:
                data[fid]['ft'] = 'void'
                changed = True
    old = (now - timedelta(days=2)).strftime('%Y-%m-%d')
    for fid in [k for k, r in data.items() if not r.get('at85') and r.get('date', '') < old]:
        del data[fid]
        changed = True
    if changed:
        _save(data)
    return snaps


def _group(rows):
    n = len(rows)
    hits = sum(1 for r in rows if sum(r['ft']) > sum(r['at85']['score']))
    priced = [r for r in rows if r['at85'].get('over')]
    pnl = sum((r['at85']['over'] - 1) if sum(r['ft']) > sum(r['at85']['score']) else -1 for r in priced)
    return {
        'n': n, 'hits': hits, 'hit_rate': round(hits / n, 3) if n else None,
        'priced': len(priced),
        'avg_odds': round(sum(r['at85']['over'] for r in priced) / len(priced), 2) if priced else None,
        'roi': round(pnl / len(priced), 3) if priced else None,
    }


def build_report(days=30, now=None):
    now = now or datetime.utcnow()
    since = (now - timedelta(days=days)).strftime('%Y-%m-%d')
    rows = [r for r in _load().values()
            if r.get('at85') and isinstance(r.get('ft'), list) and r.get('date', '') >= since]
    return {
        'days': days, 'fav_min': FAV_MIN,
        'signal': _group([r for r in rows if r.get('signal')]),
        'fav_leads': _group([r for r in rows if r.get('fav') and r.get('fav_state') == 'leads']),
        'no_fav': _group([r for r in rows if not r.get('fav')]),
        'all': _group(rows),
        'pending': sum(1 for r in _load().values() if r.get('at85') and r.get('ft') is None),
    }


def _ln(name, g):
    if not g['n']:
        return f"• {name}: пока нет матчей"
    s = f"• {name}: {g['n']} матчей, гол после 85' в {g['hit_rate'] * 100:.0f}%"
    if g['priced']:
        s += f"; кэф ТБ в среднем {g['avg_odds']:.2f} ({g['priced']} с кэфом), ROI {g['roi'] * 100:+.1f}%"
    return s


def format_report(rep):
    sig = rep['signal']
    lines = [f"⏱ Поздний гол 85'+ (бумажный трекинг, {rep['days']} дн., без ставок)",
             _ln(f"СИГНАЛ: фаворит ≥{int(FAV_MIN * 100)}% не ведёт", sig),
             _ln("фаворит ведёт", rep['fav_leads']),
             _ln("без явного фаворита", rep['no_fav']),
             _ln("все матчи", rep['all'])]
    if sig['priced'] >= 30:
        verdict = 'кэфы выше справедливых, сигнал похож на рабочий' if sig['roi'] > 0 \
            else 'букмекер уже закладывает эффект в кэф, ставки не нужны'
        lines.append(f"Вывод: {verdict}.")
    else:
        lines.append(f"Вывод рано: нужно ≥30 сигнальных матчей с кэфом, сейчас {sig['priced']}.")
    return '\n'.join(lines)


def send_weekly_report():
    from botcore import ops_digest
    text = format_report(build_report(30))
    try:
        from botcore import app_tools
        app_tools.add_review(text, kind='report', title="Поздний гол 85'+")
    except Exception:
        pass
    ok, err = ops_digest.send_admin_message(text)
    if not ok:
        logger.warning(f"late85 report: {err}")
    return ok
