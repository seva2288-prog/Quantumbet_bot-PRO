# -*- coding: utf-8 -*-
"""
«Мои ставки»: ставки пользователя, введённые вручную, отдельно от ставок бота.

Если ставка привязана к матчу бота (fixture_id) и исход из market.ALL_SELECTIONS,
бот сам ловит закрывающую линию Pinnacle (CLV) и ставит результат после матча.
Иначе результат отмечается вручную, CLV не считается.

    CLV = кэф ставки × честная вероятность закрытия − 1
    ROI = прибыль / сумма ставок (возвраты не считаются)

Хранилище: data/my_bets.db (SQLite на постоянном диске Render).
"""
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from threading import Lock

from botcore import market
from botcore.common import DATA_DIR, logger

CLOSE_WINDOW_MIN = 150
SETTLE_AFTER_MIN = 130
RESULTS = ('pending', 'win', 'loss', 'push', 'void', 'half_win', 'half_loss')

_lock = Lock()
_db = None


def set_db_path(path):
    global _db
    _db = path
    with sqlite3.connect(path) as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS my_bets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                fixture_id INTEGER,
                home TEXT, away TEXT, league TEXT,
                kickoff_utc TEXT,
                selection TEXT NOT NULL,
                odds REAL NOT NULL,
                stake REAL NOT NULL,
                bookmaker TEXT,
                note TEXT,
                close_prob REAL, close_odds REAL, close_source TEXT, close_final INTEGER DEFAULT 0,
                clv REAL,
                result TEXT DEFAULT 'pending',
                profit REAL,
                settled_at TEXT
            )""")


def _conn():
    if _db is None:
        set_db_path(os.path.join(DATA_DIR, 'my_bets.db'))
    c = sqlite3.connect(_db, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def _now():
    return datetime.now(timezone.utc)


def _num(v, name, lo, hi):
    try:
        x = float(str(v).replace(',', '.'))
    except (TypeError, ValueError):
        raise ValueError(f'{name}: нужно число')
    if not lo <= x <= hi:
        raise ValueError(f'{name}: от {lo} до {hi}')
    return x


def profit_of(result, odds, stake):
    return {'win': stake * (odds - 1), 'loss': -stake, 'push': 0.0, 'void': 0.0,
            'half_win': stake * (odds - 1) / 2, 'half_loss': -stake / 2}.get(result)


def add_bet(data, now=None):
    """data: selection (или bet_type/label ставки бота), odds, stake
    [, fixture_id, home, away, league, kickoff_ts | match_time 'дд.мм.гггг чч:мм' МСК, bookmaker, note]."""
    from botcore import clv_tracker
    sel = str(data.get('selection') or '').strip()[:40]
    if not sel and (data.get('bet_type') or data.get('label')):
        sel = (clv_tracker.normalize_selection(data.get('bet_type'), data.get('label'))
               or str(data.get('label') or '').strip()[:40])
    if not sel:
        raise ValueError('укажите исход')
    odds = _num(data.get('odds'), 'кэф', 1.01, 1000)
    stake = _num(data.get('stake'), 'сумма', 0.01, 10 ** 7)
    fid = data.get('fixture_id')
    fid = int(fid) if str(fid or '').isdigit() else None
    kick = None
    if str(data.get('kickoff_ts') or '').isdigit():
        kick = _iso(datetime.fromtimestamp(int(data['kickoff_ts']), timezone.utc))
    elif data.get('match_time'):
        k = clv_tracker.kickoff_from_msk(data['match_time'])
        kick = _iso(k) if k else None
    home, away = str(data.get('home') or '')[:80], str(data.get('away') or '')[:80]
    if not fid and not (home or away):
        raise ValueError('выберите матч или впишите команды')
    with _lock, _conn() as c:
        cur = c.execute(
            "INSERT INTO my_bets (created_at, fixture_id, home, away, league, kickoff_utc, selection, odds, stake,"
            " bookmaker, note) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (_iso(now or _now()), fid, home, away, str(data.get('league') or '')[:80], kick, sel, odds, stake,
             str(data.get('bookmaker') or '')[:40], str(data.get('note') or '')[:200]))
        return get_bet(cur.lastrowid, c)


def get_bet(bet_id, c=None):
    own = c is None
    c = c or _conn()
    try:
        r = c.execute("SELECT * FROM my_bets WHERE id=?", (int(bet_id),)).fetchone()
        return dict(r) if r else None
    finally:
        if own:
            c.close()


def set_result(bet_id, result, now=None):
    if result not in RESULTS:
        raise ValueError('неизвестный результат')
    b = get_bet(bet_id)
    if not b:
        raise ValueError('ставка не найдена')
    profit = None if result == 'pending' else round(profit_of(result, b['odds'], b['stake']), 2)
    with _lock, _conn() as c:
        c.execute("UPDATE my_bets SET result=?, profit=?, settled_at=? WHERE id=?",
                  (result, profit, None if result == 'pending' else _iso(now or _now()), int(bet_id)))
    return get_bet(bet_id)


def delete_bet(bet_id):
    with _lock, _conn() as c:
        return c.execute("DELETE FROM my_bets WHERE id=?", (int(bet_id),)).rowcount > 0


def list_bets(limit=200):
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM my_bets ORDER BY id DESC LIMIT ?", (int(limit),))]


def summary(rows=None):
    rows = list_bets(5000) if rows is None else rows
    settled = [r for r in rows if r['result'] in ('win', 'loss', 'half_win', 'half_loss')]
    staked = sum(r['stake'] for r in settled)
    profit = sum(r['profit'] or 0 for r in settled)
    clvs = [r['clv'] for r in rows if r['clv'] is not None]
    wins = sum(1 for r in settled if r['result'] in ('win', 'half_win'))
    return {
        'n': len(rows), 'pending': sum(1 for r in rows if r['result'] == 'pending'),
        'settled': len(settled), 'wins': wins,
        'staked': round(staked, 2), 'profit': round(profit, 2),
        'roi': round(profit / staked * 100, 1) if staked else None,
        'n_clv': len(clvs), 'avg_clv': round(sum(clvs) / len(clvs), 2) if clvs else None,
        'beat': round(sum(1 for x in clvs if x > 0) / len(clvs) * 100, 1) if clvs else None,
    }


# ------------------------------------------------------------
# автоматом: закрытие и результат для ставок с матчем бота
# ------------------------------------------------------------
def capture_closing(now=None, fetch=None):
    from botcore import clv_tracker
    now = now or _now()
    fetch = fetch or clv_tracker.fetch_fixture_odds
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM my_bets WHERE close_final=0 AND fixture_id IS NOT NULL AND kickoff_utc IS NOT NULL")]
    by_fid = {}
    for r in rows:
        kick = datetime.strptime(r['kickoff_utc'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
        if now >= kick:
            with _lock, _conn() as c:
                c.execute("UPDATE my_bets SET close_final=1 WHERE id=?", (r['id'],))
            continue
        if r['selection'] in market.ALL_SELECTIONS and kick - now <= timedelta(minutes=CLOSE_WINDOW_MIN):
            by_fid.setdefault(r['fixture_id'], []).append(r)
    done = 0
    for fid, bets in by_fid.items():
        try:
            data = fetch(fid)
        except Exception as e:
            logger.warning(f"my_bets close {fid}: {e}")
            continue
        for r in bets:
            cl = clv_tracker.closing_from_odds(data, r['selection']) if data else None
            if not cl:
                continue
            p, src, price = cl
            with _lock, _conn() as c:
                c.execute("UPDATE my_bets SET close_prob=?, close_odds=?, close_source=?, clv=? WHERE id=?",
                          (round(p, 5), price, src, round((r['odds'] * p - 1) * 100, 2), r['id']))
            done += 1
    return done


def settle(now=None, get_result=None):
    from botcore import clv_tracker
    now = now or _now()
    if get_result is None:
        from botcore.football_api import football_api
        get_result = football_api.get_match_result
    cutoff = _iso(now - timedelta(minutes=SETTLE_AFTER_MIN))
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM my_bets WHERE result='pending' AND fixture_id IS NOT NULL AND kickoff_utc IS NOT NULL"
            " AND kickoff_utc <= ?", (cutoff,))]
    n = 0
    for r in rows:
        if r['selection'] not in market.ALL_SELECTIONS:
            continue
        try:
            res = get_result(r['fixture_id'])
        except Exception as e:
            logger.warning(f"my_bets result {r['fixture_id']}: {e}")
            continue
        if not res:
            continue
        if res.get('status') in clv_tracker.VOID_STATUSES:
            result = 'void'
        elif res.get('is_final'):
            g = res.get('fulltime') or {}      # ставки на основное время, без дополнительного
            if g.get('home') is None or g.get('away') is None:
                g = res.get('goals') or {}
            if g.get('home') is None or g.get('away') is None:
                continue
            result = clv_tracker.outcome(r['selection'], int(g['home']), int(g['away']))
            if not result:
                continue
        else:
            continue
        set_result(r['id'], result, now)
        n += 1
    return n


def my_bets_job():
    a = capture_closing()
    b = settle()
    if a or b:
        logger.info(f"🧾 Мои ставки: закрытие {a}, рассчитано {b}")
    return a + b
