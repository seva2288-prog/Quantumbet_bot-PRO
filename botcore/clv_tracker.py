# -*- coding: utf-8 -*-
"""
Учёт CLV (Closing Line Value) по каждой рекомендованной ставке.

Зачем: прибыль на сотне ставок почти ничего не говорит (дисперсия), а CLV
сходится в десятки раз быстрее. Если бот стабильно берёт коэффициент выше,
чем справедливая цена Pinnacle перед стартом, у него есть перевес над рынком.

Как работает:
  1. record_pick() — при каждом сигнале/автоставке сохраняет взятый коэффициент,
     букмекера, стратегию, лигу и время начала (таблица clv_picks в clv_tracker.db
     на постоянном диске).
  2. capture_closing() — каждые 10 минут для ставок, чей матч начнётся в
     ближайшие CLOSE_WINDOW_MIN минут, берёт свежую линию матча и пересчитывает
     справедливую вероятность без маржи (Pinnacle, иначе медиана ≥3 букмекеров).
     Последний замер до стартового свистка и есть закрывающая линия.
  3. settle_results() — после матча ставит результат и прибыль на 1 единицу.
  4. build_report() / send_weekly_report() — отчёт в Telegram раз в неделю.

CLV считается от справедливой (без маржи) закрывающей вероятности:
    CLV = odds_taken × p_close − 1
Это ожидаемый ROI ставки, если закрывающая линия Pinnacle точна.
"""
import os
import math
import sqlite3
import logging
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.config import Config
from botcore import market, odds_age

logger = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))
CLOSE_WINDOW_MIN = 150      # за сколько минут до старта начинаем ловить закрытие
SETTLE_AFTER_MIN = 130      # когда после старта пробуем узнать результат
VOID_STATUSES = ('PST', 'CANC', 'ABD')

_lock = Lock()
_db_path = None


# ------------------------------------------------------------
# хранилище
# ------------------------------------------------------------
def _path():
    global _db_path
    if _db_path is None:
        try:
            from app.database.storage import storage
            base = storage.data_dir
        except Exception:
            base = 'data'
        os.makedirs(base, exist_ok=True)
        set_db_path(os.path.join(base, 'clv_tracker.db'))
    return _db_path


def set_db_path(path):
    """Путь к базе (тесты подставляют временный файл)."""
    global _db_path
    _db_path = path
    with sqlite3.connect(path) as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS clv_picks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                source TEXT NOT NULL,
                fixture_id INTEGER NOT NULL,
                home TEXT, away TEXT, league TEXT,
                kickoff_utc TEXT,
                selection TEXT NOT NULL,
                label TEXT,
                odds_taken REAL NOT NULL,
                bookmaker TEXT,
                close_odds REAL,
                close_prob REAL,
                close_source TEXT,
                close_at TEXT,
                close_final INTEGER DEFAULT 0,
                clv REAL,
                result TEXT,
                profit REAL,
                settled_at TEXT,
                UNIQUE(fixture_id, selection, source)
            )""")
        # сильная/слабая ставка на победу и тотал (botcore/value_filter.py)
        have = {r[1] for r in c.execute("PRAGMA table_info(clv_picks)")}
        for col, typ in (('strength', 'TEXT'), ('strength_line', 'REAL'), ('strength_shots', 'REAL'),
                         ('strength_corners', 'REAL'), ('strength_rule', 'INTEGER')):
            if col not in have:
                c.execute(f"ALTER TABLE clv_picks ADD COLUMN {col} {typ}")
        # 20.12.2026: пары двойного шанса переведены в бумагу — старые записи тоже (идемпотентно)
        c.execute("UPDATE OR IGNORE clv_picks SET source = 'paper_dc_pair' WHERE source = 'dc_pair'")
        # 27.12.2026: бумага Атлетик – Бетис (21.12, ТБ 2.75 @ 1.88) взята по устаревшей копии линии
        # (в API в ту минуту у 1xBet было 1.67) до проверки свежести кэфов — убираем из статистики
        c.execute("DELETE FROM clv_picks WHERE fixture_id = 1570494 AND source = 'paper_asian_tot'"
                  " AND selection = 'ТБ 2.75' AND odds_taken = 1.88")


def _conn():
    c = sqlite3.connect(_path(), timeout=10)
    c.row_factory = sqlite3.Row
    return c


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def _parse_iso(s):
    return datetime.strptime(s, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)


def _utcnow():
    return datetime.now(timezone.utc)


# ------------------------------------------------------------
# какая это ставка
# ------------------------------------------------------------
def normalize_selection(bet_type='', label=''):
    """Тип/подпись ставки бота -> ключ market.SELECTIONS или None."""
    t = str(bet_type or '').strip().lower()
    lb = str(label or '').strip().lower()
    if t.startswith('lm_'):
        t = t[3:]
    direct = {'п1': 'П1', '1': 'П1', 'home': 'П1',
              'п2': 'П2', '2': 'П2', 'away': 'П2',
              'x': 'X', 'draw': 'X', 'ничья': 'X',
              '1x': '1X', 'x2': 'X2',
              'over': 'ТБ 2.5', 'тб 2.5': 'ТБ 2.5', 'тб2.5': 'ТБ 2.5',
              'under': 'ТМ 2.5', 'тм 2.5': 'ТМ 2.5', 'тм2.5': 'ТМ 2.5',
              'btts': 'ОБЗ', 'обз': 'ОБЗ', 'btts_no': 'ОБЗ нет', 'обз нет': 'ОБЗ нет',
              '12': '12', 'over15': 'ТБ 1.5', 'тб 1.5': 'ТБ 1.5', 'under15': 'ТМ 1.5', 'тм 1.5': 'ТМ 1.5',
              'over35': 'ТБ 3.5', 'тб 3.5': 'ТБ 3.5', 'under35': 'ТМ 3.5', 'тм 3.5': 'ТМ 3.5'}
    if t == 'asian':                       # азиатские линии (botcore/asian.py): подпись и есть ключ
        from botcore import asian
        return str(label).strip() if asian.parse(label) else None
    if t in direct:
        return direct[t]
    head = lb.split(' (')[0].split(' 📉')[0].split(' 📈')[0].strip()
    if head in direct:
        return direct[head]
    for key in ('тм 2.5', 'тб 2.5', 'обз нет', '1x', 'x2'):
        if key in lb:
            return direct[key]
    return None


def kickoff_from_msk(match_time):
    """'дд.мм.гггг чч:мм' (МСК) -> datetime UTC или None."""
    try:
        return datetime.strptime(str(match_time), '%d.%m.%Y %H:%M').replace(tzinfo=MSK).astimezone(timezone.utc)
    except Exception:
        return None


def outcome(selection, hg, ag):
    """'win' | 'loss' для ставки на основное время."""
    total = hg + ag
    won = {
        'П1': hg > ag, 'X': hg == ag, 'П2': ag > hg,
        '1X': hg >= ag, 'X2': ag >= hg,
        'ТБ 2.5': total > 2.5, 'ТМ 2.5': total < 2.5,
        'ОБЗ': hg > 0 and ag > 0, 'ОБЗ нет': not (hg > 0 and ag > 0),
        '12': hg != ag, 'ТБ 1.5': total > 1.5, 'ТМ 1.5': total < 1.5,
        'ТБ 3.5': total > 3.5, 'ТМ 3.5': total < 3.5,
    }.get(selection)
    if won is None:
        return None
    return 'win' if won else 'loss'


# ------------------------------------------------------------
# 1. запись ставки
# ------------------------------------------------------------
def record_pick(match, source=None, best_bet=None, now=None):
    """Сохраняет рекомендованную ставку. True, если записана новая."""
    if not getattr(Config, 'CLV_TRACKER_ENABLED', True):
        return False
    try:
        bb = best_bet or (match or {}).get('best_bet') or {}
        fid = match.get('fixture_id')
        odds = float(bb.get('odds') or 0)
        sel = normalize_selection(bb.get('type'), bb.get('label'))
        if not fid or odds <= 1.0 or not sel:
            return False
        kick = kickoff_from_msk(match.get('match_time'))
        src = source or match.get('source') or 'unknown'
        with _lock, _conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO clv_picks (created_at, source, fixture_id, home, away, league,"
                " kickoff_utc, selection, label, odds_taken, bookmaker) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (_iso(now or _utcnow()), src, int(fid), match.get('home', ''), match.get('away', ''),
                 match.get('league', ''), _iso(kick) if kick else None, sel,
                 str(bb.get('label', sel)), odds, str(bb.get('bookmaker') or '—')))
            added = cur.rowcount > 0
    except Exception as e:
        logger.error(f"clv record_pick: {e}")
        return False
    if added:
        try:
            from botcore import value_filter
            if value_filter.market_of(sel):
                value_filter.tag_picks()
        except Exception as e:
            logger.error(f"value_filter tag: {e}")
    return added


def update_kickoffs(match_times):
    """Переносы: {fixture_id: 'дд.мм.гггг чч:мм' МСК} -> новое время начала у незакрытых записей."""
    with _lock, _conn() as c:
        for fid, mt in (match_times or {}).items():
            kick = kickoff_from_msk(mt)
            if kick:
                c.execute("UPDATE clv_picks SET kickoff_utc = ? WHERE fixture_id = ? AND close_final = 0"
                          " AND result IS NULL AND kickoff_utc <> ?", (_iso(kick), int(fid), _iso(kick)))


def clv_by_fixture(fixture_ids):
    """{fixture_id: {'clv', 'close_odds', 'close_source', 'close_final', 'odds_taken'}} для карточек приложения.
    Если по матчу несколько записей — берём ту, где CLV уже посчитан.
    strength — пометки ставок матча на победу и тотал: {'П1': 'strong'}."""
    fids = sorted({int(f) for f in (fixture_ids or []) if str(f).isdigit()})
    if not fids:
        return {}
    out = {}
    try:
        with _conn() as c:
            for i in range(0, len(fids), 500):
                chunk = fids[i:i + 500]
                rows = c.execute(
                    "SELECT fixture_id, clv, close_odds, close_source, close_final, odds_taken, selection, strength"
                    f" FROM clv_picks WHERE fixture_id IN ({','.join('?' * len(chunk))})"
                    " AND source NOT LIKE 'paper\\_%' ESCAPE '\\'", chunk).fetchall()
                for r in rows:
                    cur = out.get(r['fixture_id'])
                    marks = cur['strength'] if cur else {}
                    if cur is None or (cur['clv'] is None and r['clv'] is not None):
                        out[r['fixture_id']] = {k: r[k] for k in r.keys() if k not in ('fixture_id', 'selection')}
                    if r['strength']:
                        marks[r['selection']] = r['strength']
                    out[r['fixture_id']]['strength'] = marks
    except Exception as e:
        logger.error(f"clv_by_fixture: {e}")
    return out


# ------------------------------------------------------------
# 2. закрывающая линия
# ------------------------------------------------------------
def fetch_fixture_odds(fixture_id, now=None):
    """Свежая линия матча из API-Football в формате _extract_best_odds (мимо старых ответов API)."""
    from botcore.football_api import football_api
    data = football_api._make_request(
        '/odds', {'fixture': fixture_id, 'timezone': odds_age.fixture_timezone(now)})
    books = []
    for item in (data or {}).get('response') or []:
        books.extend(item.get('bookmakers') or [])
    if not books:
        return None
    out = football_api._extract_best_odds(books)
    out['updated_at'] = odds_age.response_update(data['response'])
    out['kickoff_ts'] = (data['response'][0].get('fixture') or {}).get('timestamp')
    return out


def closing_from_odds(odds_data, selection):
    """-> (p_fair, source, sharp_price) или None."""
    spec = market.ALL_SELECTIONS.get(selection)
    if not spec:
        from botcore import asian
        return asian.closing(odds_data, selection)
    mkt, parts, price_key = spec
    fair = market.fair_probabilities(
        odds_data, markets={**market.MARKETS, **market.EXTRA_MARKETS}).get(mkt)
    if not fair:
        return None
    p = sum(fair['probs'][k] for k in parts)
    price = None
    for name, bm in ((odds_data or {}).get('all_bookmakers') or {}).items():
        if name == fair['source']:
            price = float(bm.get(price_key) or 0) or None
    return p, fair['source'], price


def capture_closing(now=None, fetch=None):
    """Обновляет закрывающую линию для матчей, которые скоро начнутся. -> число замеров."""
    now = now or _utcnow()
    fetch = fetch or fetch_fixture_odds
    with _conn() as c:
        rows = c.execute("SELECT * FROM clv_picks WHERE close_final = 0").fetchall()
    done = 0
    by_fid = {}
    for r in rows:
        kick = _parse_iso(r['kickoff_utc']) if r['kickoff_utc'] else None
        if kick is None or now >= kick:
            with _lock, _conn() as c:   # матч начался: последний замер и есть закрытие
                c.execute("UPDATE clv_picks SET close_final = 1 WHERE id = ?", (r['id'],))
            continue
        if kick - now <= timedelta(minutes=CLOSE_WINDOW_MIN):
            by_fid.setdefault(r['fixture_id'], []).append(r)
    for fid, picks in by_fid.items():
        try:
            odds_data = fetch(fid)
        except Exception as e:
            logger.error(f"clv fetch {fid}: {e}")
            continue
        if not odds_data:
            continue
        upd = odds_data.get('updated_at')
        for r in picks:
            # линия не обновлялась после ставки: это тот же снимок, по которому её выбрали,
            # CLV по нему просто повторил бы заявленный перевес
            if upd and upd <= r['created_at']:
                continue
            cl = closing_from_odds(odds_data, r['selection'])
            if not cl:
                continue
            p, src, price = cl
            clv = (r['odds_taken'] * p - 1) * 100
            with _lock, _conn() as c:
                c.execute("UPDATE clv_picks SET close_prob=?, close_source=?, close_odds=?, close_at=?, clv=?"
                          " WHERE id=?", (round(p, 5), src, price, upd or _iso(now), round(clv, 2), r['id']))
            done += 1
    if done:
        logger.info(f"📊 CLV: обновлено закрытие для {done} ставок")
    return done


# ------------------------------------------------------------
# 3. результат
# ------------------------------------------------------------
def settle_results(now=None, get_result=None):
    now = now or _utcnow()
    if get_result is None:
        from botcore.football_api import football_api
        get_result = football_api.get_match_result
    cutoff = _iso(now - timedelta(minutes=SETTLE_AFTER_MIN))
    with _conn() as c:
        rows = c.execute("SELECT * FROM clv_picks WHERE result IS NULL AND kickoff_utc IS NOT NULL"
                         " AND kickoff_utc <= ?", (cutoff,)).fetchall()
    settled = 0
    cache = {}
    for r in rows:
        fid = r['fixture_id']
        if fid not in cache:
            try:
                cache[fid] = get_result(fid)
            except Exception as e:
                logger.error(f"clv result {fid}: {e}")
                cache[fid] = None
        res = cache[fid]
        if not res:
            continue
        status = res.get('status')
        if status in VOID_STATUSES:
            result, profit = 'void', 0.0
        elif res.get('is_final'):
            g = res.get('goals') or {}
            g90 = res.get('goals90') or {}
            if status in ('AET', 'PEN') and g90.get('home') is not None and g90.get('away') is not None:
                g = g90
            if g.get('home') is None or g.get('away') is None:
                continue
            result = outcome(r['selection'], int(g['home']), int(g['away']))
            if result is not None:
                profit = r['odds_taken'] - 1 if result == 'win' else -1.0
            else:   # азиатские линии: возврат и половинные исходы
                from botcore import asian
                res_a = asian.outcome(r['selection'], int(g['home']), int(g['away']), r['odds_taken'])
                if res_a is None:
                    continue
                result, profit = res_a
        else:
            continue
        with _lock, _conn() as c:
            c.execute("UPDATE clv_picks SET result=?, profit=?, settled_at=? WHERE id=?",
                      (result, round(profit, 4), _iso(now), r['id']))
        settled += 1
    return settled


# ------------------------------------------------------------
# 4. отчёт
# ------------------------------------------------------------
def _summary(rows):
    clvs = [r['clv'] for r in rows if r['clv'] is not None and r['close_final']]
    settled = [r for r in rows if r['result'] in ('win', 'loss', 'push')]
    profit = sum(r['profit'] for r in settled)
    s = {
        'n': len(rows), 'n_clv': len(clvs),
        'n_pinnacle': sum(1 for r in rows if r['close_final'] and market._is_sharp(r['close_source'])),
        'avg_clv': sum(clvs) / len(clvs) if clvs else None,
        'beat': sum(1 for x in clvs if x > 0),
        'n_settled': len(settled), 'wins': sum(1 for r in settled if r['result'] == 'win'),
        'profit': profit, 'roi': profit / len(settled) * 100 if settled else None,
        't': None,
    }
    if len(clvs) >= 2:
        m = s['avg_clv']
        sd = math.sqrt(sum((x - m) ** 2 for x in clvs) / (len(clvs) - 1))
        s['t'] = m / (sd / math.sqrt(len(clvs))) if sd > 0 else None
    return s


def _fmt(v, suffix='%', signed=True):
    if v is None:
        return '—'
    return f"{v:+.1f}{suffix}" if signed else f"{v:.1f}{suffix}"


def _line(name, s):
    beat = f"{s['beat'] / s['n_clv'] * 100:.0f}%" if s['n_clv'] else '—'
    return (f"• {name}: {s['n']} ст. | CLV {_fmt(s['avg_clv'])} | обогнали {beat}"
            f" | ROI {_fmt(s['roi'])} ({s['n_settled']})")


def _verdict(s):
    if s['n_clv'] < 30:
        return "⏳ Замеров меньше 30 — выводы делать рано, копим статистику."
    t = s['t'] or 0
    if t >= 2:
        return "✅ Бот устойчиво берёт цену лучше закрытия: перевес над рынком похож на настоящий."
    if t <= -2:
        return "❌ Бот устойчиво берёт цену хуже закрытия: на длинной дистанции это минус."
    return "➖ Средний CLV пока статистически неотличим от нуля."


def build_report(days=7, now=None):
    import html
    now = now or _utcnow()
    since = _iso(now - timedelta(days=days))
    with _conn() as c:
        week = c.execute("SELECT * FROM clv_picks WHERE kickoff_utc >= ? AND kickoff_utc <= ?",
                         (since, _iso(now))).fetchall()
        allr = c.execute("SELECT * FROM clv_picks WHERE kickoff_utc <= ?", (_iso(now),)).fetchall()
    # бумажные стратегии (botcore/paper.py) не ставятся: в итогах их нет, только отдельный блок
    paper_all = [r for r in allr if str(r['source']).startswith('paper_')]
    week = [r for r in week if not str(r['source']).startswith('paper_')]
    allr = [r for r in allr if not str(r['source']).startswith('paper_')]
    d0 = (now - timedelta(days=days)).astimezone(MSK).strftime('%d.%m')
    d1 = now.astimezone(MSK).strftime('%d.%m')
    s = _summary(week)
    msg = [f"📊 <b>CLV-отчёт за {days} дн.</b> ({d0}–{d1})", ""]
    if not week:
        msg.append("Ставок с начавшимися матчами за период нет.")
    else:
        beat = f"{s['beat']} из {s['n_clv']} ({s['beat'] / s['n_clv'] * 100:.0f}%)" if s['n_clv'] else '—'
        msg += [
            f"Ставок: <b>{s['n']}</b> | с закрывающей линией: {s['n_clv']} (Pinnacle: {s['n_pinnacle']})",
            f"Средний CLV: <b>{_fmt(s['avg_clv'])}</b>",
            f"Обогнали линию: <b>{beat}</b>",
            f"Рассчитано: {s['n_settled']} | выиграно {s['wins']} | "
            f"ROI (1 ед.): <b>{_fmt(s['roi'])}</b> | профит {s['profit']:+.2f} ед.",
            "",
            "<b>По стратегиям:</b>",
        ]
        groups = {}
        for r in week:
            groups.setdefault(r['source'], []).append(r)
        for name, rs in sorted(groups.items(), key=lambda x: -len(x[1])):
            msg.append(_line(html.escape(name), _summary(rs)))
        msg += ["", "<b>По лигам:</b>"]
        groups = {}
        for r in week:
            groups.setdefault(r['league'] or '?', []).append(r)
        top = sorted(groups.items(), key=lambda x: -len(x[1]))
        for name, rs in top[:8]:
            msg.append(_line(html.escape(name), _summary(rs)))
        if len(top) > 8:
            msg.append(f"• … ещё {len(top) - 8} лиг")
    sa = _summary(allr)
    msg += ["", f"<b>За всё время:</b> {sa['n']} ст. | CLV {_fmt(sa['avg_clv'])} "
                f"({sa['n_clv']} замеров) | ROI {_fmt(sa['roi'])} ({sa['n_settled']})",
            _verdict(sa),
            ]
    try:
        from botcore import value_filter
        sl = value_filter.report_lines(now)
    except Exception as e:
        logger.error(f"value_filter report: {e}")
        sl = []
    if sl:
        msg += ["", "<b>Сильные и слабые ставки (за всё время):</b>"] + sl
    if paper_all:
        from botcore.strategy_auto import source_name
        groups = {}
        for r in paper_all:
            groups.setdefault(r['source'], []).append(r)
        msg += ["", "<b>Бумажные стратегии (без ставок, за всё время):</b>"]
        for name, rs in sorted(groups.items()):
            msg.append(_line(html.escape(source_name(name)), _summary(rs)))
    try:
        from botcore import cards_paper
        cl = cards_paper.report_lines()
    except Exception as e:
        logger.error(f"cards_paper report: {e}")
        cl = []
    if cl:
        msg += ["", "<b>Бумага: карточки (за всё время):</b>"] + [html.escape(x) for x in cl]
    try:
        from botcore import live_probable
        hl = live_probable.live71_report_lines() + live_probable.ht2_report_lines()
    except Exception as e:
        logger.error(f"live paper report: {e}")
        hl = []
    if hl:
        msg += ["", "<b>Бумага: лайв</b>"] + [html.escape(x) for x in hl]
    msg += [
            "", "<i>CLV = взятый кэф × справедливая вероятность Pinnacle без маржи перед стартом − 1. "
                "Это ожидаемый ROI ставки; он сходится намного быстрее фактического.</i>"]
    return "\n".join(msg)


def send_weekly_report():
    from botcore.common import send_telegram
    try:
        settle_results()
    except Exception as e:
        logger.error(f"clv settle before report: {e}")
    text = build_report(7)
    try:
        from botcore import app_tools
        app_tools.add_review(text, kind='report', title='CLV за неделю')
    except Exception:
        pass
    send_telegram(text)
    return True
