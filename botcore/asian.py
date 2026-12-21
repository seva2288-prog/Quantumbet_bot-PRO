# -*- coding: utf-8 -*-
"""
Бумага «Азиатские линии»: то же рыночное правило, что у рыночных стратегий бота,
но на всех линиях азиатской форы и на азиатских тоталах (2, 2.25, 2.75, 3 …).

Правило: честная вероятность стороны = линия Pinnacle без маржи (степенной метод) на той же
линии; ставка, если лучший кэф контор × p − 1 от ASIAN_MIN_EDGE до MARKET_MAX_EDGE.
Только основная линия Pinnacle и соседние (±ASIAN_LINE_RANGE). Одна ставка на матч в каждом рынке: paper_asian_ah (фора) и paper_asian_tot (тотал, кроме 2.5 —
его уже берут рыночные стратегии). Только запись в CLV-трекер, без сигналов и автоставок.

Бэктест (project files backtest/asian_lines, 21.12.2026): основная линия форы football-data
19/20–25/26, перевес 2–15% на открытии. Bet365: ROI +11.6% / +6.9%, CLV +5.0% / +2.0%
(17–21 / 22+, ~180 ставок в каждом периоде); лучший кэф рынка: ROI +5.4% / +7.0%, CLV +3.4% / +2.5%.
Инверсия в минусе. Азиатских тоталов в истории нет — их проверяем только вживую.

Расчёт четвертных линий: ставка делится пополам на соседние линии (−0.25 = 0 и −0.5),
целые линии при ровном счёте — возврат.
"""
import logging
import re
from statistics import median

from app.config import Config
from botcore import market

logger = logging.getLogger(__name__)

SOURCES = {'ah': 'paper_asian_ah', 'ou': 'paper_asian_tot'}
NAMES = {'paper_asian_ah': 'Бумага: азиатская фора', 'paper_asian_tot': 'Бумага: азиатские тоталы'}
EXCLUDED_BOOKS = ('pinnacle', 'betfair')       # Pinnacle — эталон, Betfair — биржа с комиссией
SKIP_TOTALS = ('2.5',)                         # ТБ/ТМ 2.5 уже в рыночных стратегиях
SIDES = {'ah': ('H', 'A'), 'ou': ('O', 'U')}

_AH_RE = re.compile(r'^Ф([12]) ([+-]?\d+(?:\.\d+)?)$')
_OU_RE = re.compile(r'^(ТБ|ТМ) (\d+(?:\.\d+)?)$')


def _num(x):
    """Как football_api._line_key: -0.25 -> '-0.25', 2.0 -> '2', -0.0 -> '0'."""
    k = f"{float(x):g}"
    return '0' if k == '-0' else k


def label(kind, line_key, side):
    """Подпись ставки. Фора — своя линия стороны: 'Ф1 -0.25', 'Ф2 +0.25'; тотал — 'ТБ 2.75'."""
    line = float(line_key)
    if kind == 'ah':
        own = line if side == 'H' else -line
        return f"Ф{'1' if side == 'H' else '2'} {'+' if own >= 0 else '-'}{_num(abs(own))}"
    return f"{'ТБ' if side == 'O' else 'ТМ'} {_num(line)}"


def parse(sel):
    """'Ф1 -0.25' -> ('ah', 'H', -0.25); 'ТМ 2.75' -> ('ou', 'U', 2.75); иначе None."""
    s = str(sel or '').strip()
    m = _AH_RE.match(s)
    if m:
        return 'ah', 'H' if m.group(1) == '1' else 'A', float(m.group(2))
    m = _OU_RE.match(s)
    if m:
        return 'ou', 'O' if m.group(1) == 'ТБ' else 'U', float(m.group(2))
    return None


def _pair_key(kind, side, own_line):
    """Ключ пары в odds_data['asian'][bm][kind]: для формы — линия хозяев."""
    if kind == 'ah':
        return _num(own_line if side == 'H' else -own_line)
    return _num(own_line)


def returns(sel, hg, ag, odds=2.0):
    """Возврат ставки в 1 ед. (с учётом половинных исходов) или None, если ставка не азиатская."""
    p = parse(sel)
    if not p:
        return None
    kind, side, line = p
    if kind == 'ah':
        diff = (hg - ag) if side == 'H' else (ag - hg)
        margin = diff + line
    else:
        total = hg + ag
        margin = (total - line) if side == 'O' else (line - total)

    def part(m):
        return odds if m > 1e-9 else (1.0 if abs(m) <= 1e-9 else 0.0)
    if round(line * 4) % 2:          # четвертная линия: две половины по соседним линиям
        return 0.5 * part(margin - 0.25) + 0.5 * part(margin + 0.25)
    return part(margin)


def outcome(sel, hg, ag, odds):
    """-> (result, profit): result 'win' / 'loss' / 'push' (полувыигрыш — 'win', полупроигрыш — 'loss')."""
    r = returns(sel, hg, ag, odds)
    if r is None:
        return None
    profit = round(r - 1, 4)
    if abs(profit) < 1e-9:
        return 'push', 0.0
    return ('win' if profit > 0 else 'loss'), profit


def _books(odds_data):
    return (odds_data or {}).get('asian') or {}


def _sharp(odds_data, kind, key):
    """-> (name, (p1, p2), (o1, o2)) по Pinnacle на этой линии или None."""
    a, b = SIDES[kind]
    for name, bm in _books(odds_data).items():
        if not market._is_sharp(name):
            continue
        pair = ((bm or {}).get(kind) or {}).get(key) or {}
        o1, o2 = float(pair.get(a) or 0), float(pair.get(b) or 0)
        p = market.devig([o1, o2])
        if p:
            return name, p, (o1, o2)
    return None


def _best_soft(odds_data, kind, key, side, stale_ratio=market.STALE_RATIO):
    quotes = []
    for name, bm in _books(odds_data).items():
        if any(x in (name or '').lower() for x in EXCLUDED_BOOKS):
            continue
        o = float((((bm or {}).get(kind) or {}).get(key) or {}).get(side) or 0)
        if o > 1.0:
            quotes.append((o, name))
    quotes.sort(reverse=True)
    while len(quotes) >= 3:                     # как market.best_price: явно устаревшую цену не берём
        if quotes[0][0] <= median(q for q, _ in quotes[1:]) * stale_ratio:
            break
        quotes.pop(0)
    return quotes[0] if quotes else (0.0, None)


def main_line(odds_data, kind):
    """Основная линия Pinnacle: где кэфы сторон ближе всего друг к другу. -> float или None."""
    best = None
    for name, bm in _books(odds_data).items():
        if not market._is_sharp(name):
            continue
        a, b = SIDES[kind]
        for key, pair in ((bm or {}).get(kind) or {}).items():
            o1, o2 = float(pair.get(a) or 0), float(pair.get(b) or 0)
            if o1 > 1.0 and o2 > 1.0 and (best is None or abs(o1 - o2) < best[0]):
                best = (abs(o1 - o2), float(key))
        break
    return best[1] if best else None


def evaluate(odds_data, line_range=None):
    """Стороны линий рядом с основной (±line_range) с ценой Pinnacle:
    [{kind, label, prob, odds, bookmaker, edge}], edge в долях.
    Бэктест был на основной линии; дальние линии (Ф1 −2, ТБ 4.5) у Pinnacle с большей маржой — не берём."""
    rng = getattr(Config, 'ASIAN_LINE_RANGE', 0.25) if line_range is None else line_range
    rows = []
    keys = set()
    for bm in _books(odds_data).values():
        for kind in ('ah', 'ou'):
            keys.update((kind, k) for k in ((bm or {}).get(kind) or {}))
    mains = {kind: main_line(odds_data, kind) for kind in ('ah', 'ou')}
    for kind, key in sorted(keys):
        if kind == 'ou' and key in SKIP_TOTALS:
            continue
        if mains[kind] is None or abs(float(key) - mains[kind]) > rng + 1e-9:
            continue
        sh = _sharp(odds_data, kind, key)
        if not sh:
            continue
        for j, side in enumerate(SIDES[kind]):
            odds, bookmaker = _best_soft(odds_data, kind, key, side)
            if odds <= 1.0:
                continue
            p = sh[1][j]
            rows.append({'kind': kind, 'label': label(kind, key, side), 'prob': p, 'odds': odds,
                         'bookmaker': bookmaker, 'edge': p * odds - 1})
    return rows


def best_picks(odds_data, min_edge=None, max_edge=None):
    """Лучшая ставка в каждом рынке (фора / тотал) с перевесом в коридоре. -> {kind: row}"""
    lo = (getattr(Config, 'ASIAN_MIN_EDGE', 2.0) if min_edge is None else min_edge) / 100
    hi = (getattr(Config, 'MARKET_MAX_EDGE', 15.0) if max_edge is None else max_edge) / 100
    out = {}
    for r in evaluate(odds_data):
        if lo <= r['edge'] <= hi and (r['kind'] not in out or r['edge'] > out[r['kind']]['edge']):
            out[r['kind']] = r
    return out


def closing(odds_data, sel):
    """Закрытие для CLV-трекера: (p_fair, source, цена Pinnacle) или None."""
    p = parse(sel)
    if not p:
        return None
    kind, side, line = p
    sh = _sharp(odds_data, kind, _pair_key(kind, side, line))
    if not sh:
        return None
    j = SIDES[kind].index(side)
    return sh[1][j], sh[0], sh[2][j]


def _already(fid, source):
    """У матча уже есть бумажная ставка этого рынка (повторный поиск не добавляет вторую линию)."""
    from botcore import clv_tracker
    try:
        with clv_tracker._conn() as c:
            return c.execute("SELECT 1 FROM clv_picks WHERE fixture_id=? AND source=? LIMIT 1",
                             (int(fid), source)).fetchone() is not None
    except Exception:
        return False


def record_picks(matches, get_odds=None, record=None, parse_time=None):
    """Пишет бумажные ставки на азиатские линии в CLV-трекер (лиги рыночных стратегий). -> число новых."""
    if not getattr(Config, 'ASIAN_PAPER_ENABLED', True):
        return 0
    from botcore import clv_tracker
    if get_odds is None:
        from botcore.football_api import football_api
        get_odds = football_api.get_match_odds
    record = record or clv_tracker.record_pick
    if parse_time is None:
        from botcore.common import parse_match_time_to_msk as parse_time
    leagues = set(getattr(Config, 'MARKET_LEAGUE_IDS', None) or [])
    added = checked = 0
    for match in matches or []:
        fx = (match or {}).get('fixture') or {}
        lg = (match or {}).get('league') or {}
        fid = fx.get('id')
        try:
            lid = int(lg.get('id'))
        except (TypeError, ValueError):
            continue
        if not fid or (leagues and lid not in leagues):
            continue
        if ((fx.get('status') or {}).get('short') or 'NS') not in ('NS', 'TBD'):
            continue
        try:
            fo = match.get('_preloaded_odds') or get_odds(fid)
        except Exception as e:
            logger.error(f"[asian] кэфы {fid}: {e}")
            continue
        if not fo or not fo.get('asian'):
            continue
        checked += 1
        teams = match.get('teams') or {}
        pick = {'fixture_id': fid, 'home': (teams.get('home') or {}).get('name', ''),
                'away': (teams.get('away') or {}).get('name', ''), 'league': lg.get('name', ''),
                'match_time': parse_time(fx.get('date', ''))}
        for kind, r in best_picks(fo).items():
            if _already(fid, SOURCES[kind]):
                continue
            bb = {'type': 'asian', 'label': r['label'], 'odds': r['odds'], 'bookmaker': r['bookmaker'],
                  'prob': round(r['prob'] * 100, 1)}
            if record(pick, source=SOURCES[kind], best_bet=bb):
                added += 1
    logger.info(f"📝 Азиатские линии (бумага): проверено {checked} матчей, новых записей {added}")
    return added
