# -*- coding: utf-8 -*-
"""
Бумажная стратегия «Карточки»: ТБ/ТМ жёлтых карточек с поправкой на судью.

Бэктест (project files backtest/corners_cards/): по истории 7 лиг на тотал жёлтых
влияют средние команд (коэф. 0.66) и судья (0.68 ± 0.06). В реальных линиях Pinnacle
(101 матч, декабрь 2026) судья весит 0.38 ± 0.13, то есть примерно вдвое слабее.
Перевес не доказан: на 71 сыгранном матче модель была в минусе. Поэтому только бумага:
ставки пишутся в свой журнал (data/cards_paper.json), без сигналов и автоставок.

Формула:
    ср_команд = (жёлтые в матчах хозяев за 10 игр + то же у гостей) / 2   # «за+против»
    эффект_судьи = Σ(жёлтых в его матчах − средняя лиги) / (матчей + 10)
    μ = 1.42 + 0.663 × ср_команд + 0.68 × эффект_судьи
    P(больше линии) — отрицательное биномиальное, дисперсия = 1.16 × μ
Ставка, если модель × лучший кэф − 1 ≥ CARDS_MIN_EDGE на одной из сторон основной линии
Pinnacle; инверсия (другая сторона, лучший кэф) пишется рядом. CLV — к линии Pinnacle
за ≤ 20 мин до старта (если линия сдвинулась, вероятность на нашей линии считается
через среднее, заложенное в закрывающую линию). Расчёт — по жёлтым + красным из статистики.

Запросы: 1 список матчей на 2 дня за прогон + на новый матч 1 (кэфы) + 2 (последние игры
команд) + 1 (их статистика); закрытие 1; расчёт и обновление судей — по 1 на 20 матчей.
"""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.config import Config
from botcore.common import DATA_DIR, logger

BET_ID = 80                       # API-Football: Cards Over/Under
DEFAULT_LEAGUES = [39, 40, 61, 78, 135, 140, 141]   # лиги, где у Pinnacle есть линия на карточки
COEF = (1.42, 0.663, 0.68)        # μ = a + b·ср_команд + c·эффект_судьи (22/23–26/27, 9.2k матчей)
VAR_MEAN = 1.16
REF_SHRINK = 10
TEAM_LAST = 10
WINDOW_H = (1, 30)                # ищем ставку за 1…30 ч до старта (судья обычно известен за 1–2 дня)
CLOSE_MIN = 20                    # закрывающая линия — за ≤ 20 мин до старта
NAMES = {'paper_cards': 'Бумага: карточки (судья)',
         'paper_cards_inv': 'Бумага: карточки, инверсия'}
TARGET = 200                      # ставок с CLV до решения
_SEED = os.path.join(os.path.dirname(__file__), 'cards_seed.json')

_lock = Lock()
_path = None


def set_path(p):
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, 'cards_paper.json')


def _load():
    try:
        with open(_file(), encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        d = {}
    if 'referees' not in d:
        try:
            with open(_SEED, encoding='utf-8') as f:
                seed = json.load(f)
        except Exception:
            seed = {}
        d['referees'] = seed.get('referees', {})        # имя -> [Σ(жёлтые − средняя лиги), матчей]
        d['league_mean'] = seed.get('league_mean', {})  # id лиги -> средняя жёлтых за матч
        d['updated_to'] = seed.get('built', '')         # матчи до этой даты уже учтены
    d.setdefault('done', {})       # fixture_id -> время обработки
    d.setdefault('picks', [])      # бумажные ставки
    d.setdefault('log', [])        # все обработанные матчи (для калибровки)
    return d


def _save(d):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=4)).strftime('%Y-%m-%d')
    d['done'] = {k: v for k, v in d['done'].items() if v >= cutoff}
    d['log'] = d['log'][-5000:]
    d['picks'] = d['picks'][-5000:]
    tmp = _file() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, _file())


def _api():
    from botcore.football_api import football_api
    return football_api._make_request


def _leagues():
    return list(getattr(Config, 'CARDS_LEAGUE_IDS', None) or DEFAULT_LEAGUES)


# ------------------------------------------------------------
# формула
# ------------------------------------------------------------
def ref_key(name):
    """'Anthony Taylor, England' -> 'Anthony Taylor'."""
    return str(name or '').split(',')[0].strip()


def ref_effect(state, name):
    s, n = state['referees'].get(ref_key(name), (0.0, 0))
    return s / (n + REF_SHRINK)


def model_mean(team_avg, ref_eff):
    a, b, c = COEF
    return a + b * team_avg + c * ref_eff


def p_over(mu, line, vm=VAR_MEAN):
    """P(X > line) для отрицательного биномиального со средним mu и дисперсией vm·mu."""
    mu = max(float(mu), 0.05)
    q = 1.0 / vm
    r = mu * q / (1 - q)
    k_max = int(math.floor(line))
    cdf = 0.0
    for k in range(k_max + 1):
        cdf += math.exp(math.lgamma(k + r) - math.lgamma(k + 1) - math.lgamma(r)
                        + r * math.log(q) + k * math.log(1 - q))
    return max(0.0, min(1.0, 1.0 - cdf))


def implied_mean(line, p_over_fair, vm=VAR_MEAN):
    lo, hi = 0.3, 40.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if p_over(mid, line, vm) < p_over_fair:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def parse_lines(odds_response):
    """Ответ /odds -> {линия: {букмекер: {'over': кэф, 'under': кэф}}} (только x.5)."""
    out = {}
    for item in (odds_response or {}).get('response') or []:
        for bm in item.get('bookmakers') or []:
            for bet in bm.get('bets') or []:
                if bet.get('id') != BET_ID:
                    continue
                for v in bet.get('values') or []:
                    parts = str(v.get('value') or '').split()
                    if len(parts) != 2 or parts[0] not in ('Over', 'Under'):
                        continue
                    try:
                        line, odd = float(parts[1]), float(v.get('odd'))
                    except (TypeError, ValueError):
                        continue
                    if line % 1 != 0.5 or odd <= 1.0:
                        continue
                    out.setdefault(line, {}).setdefault(bm.get('name', '?'), {})[parts[0].lower()] = odd
    return out


def pinnacle_main(lines):
    """-> (линия, p_over без маржи) по самой ровной линии Pinnacle или None."""
    best = None
    for line, books in lines.items():
        o = books.get('Pinnacle') or {}
        if 'over' not in o or 'under' not in o:
            continue
        io, iu = 1 / o['over'], 1 / o['under']
        gap = abs(io - iu)
        if best is None or gap < best[0]:
            best = (gap, line, io / (io + iu))
    return (best[1], best[2]) if best else None


def best_side(lines, line, side):
    """Лучший кэф на сторону ('over'/'under') линии -> (кэф, букмекер)."""
    price, book = 0.0, ''
    for name, o in (lines.get(line) or {}).items():
        if o.get(side, 0) > price:
            price, book = o[side], name
    return price, book


def decide(mu, line, lines, min_edge=None):
    """-> (side, price, book, p_model, edge) лучшей стороны с перевесом ≥ min_edge или None."""
    min_edge = getattr(Config, 'CARDS_MIN_EDGE', 3.0) if min_edge is None else min_edge
    po = p_over(mu, line)
    cands = []
    for side, p in (('over', po), ('under', 1 - po)):
        price, book = best_side(lines, line, side)
        if price > 1.0:
            cands.append((p * price - 1, side, price, book, p))
    if not cands:
        return None
    edge, side, price, book, p = max(cands)
    if edge * 100 < min_edge:
        return None
    return side, price, book, p, edge


# ------------------------------------------------------------
# данные
# ------------------------------------------------------------
def _yellows(fixture_item):
    """Статистика матча -> {team_id: (жёлтые, красные)}."""
    out = {}
    for s in fixture_item.get('statistics') or []:
        tid = int((s.get('team') or {}).get('id') or 0)
        y = r = 0
        for t in s.get('statistics') or []:
            if t.get('type') == 'Yellow Cards':
                y = int(t.get('value') or 0)
            elif t.get('type') == 'Red Cards':
                r = int(t.get('value') or 0)
        out[tid] = (y, r)
    return out


def _by_ids(ids, request):
    res = {}
    ids = list(ids)
    for i in range(0, len(ids), 20):
        data = request('/fixtures', {'ids': '-'.join(str(x) for x in ids[i:i + 20])}) or {}
        for m in data.get('response') or []:
            res[int((m.get('fixture') or {}).get('id') or 0)] = m
    return res


def team_avg(home_id, away_id, request):
    """Средние жёлтых (в матчах команды, обе стороны) за последние 10 игр, среднее двух команд."""
    last = {}
    for tid in (home_id, away_id):
        data = request('/fixtures', {'team': tid, 'last': TEAM_LAST}) or {}
        last[tid] = [int(m['fixture']['id']) for m in data.get('response') or []
                     if ((m.get('fixture') or {}).get('status') or {}).get('short') in ('FT', 'AET', 'PEN')]
    stats = _by_ids(set(last[home_id]) | set(last[away_id]), request)
    avgs = []
    for tid in (home_id, away_id):
        tot = [sum(y for y, _ in _yellows(stats[f]).values()) for f in last[tid]
               if f in stats and _yellows(stats[f])]
        if len(tot) < 5:
            return None
        avgs.append(sum(tot) / len(tot))
    return sum(avgs) / 2


def _kick(fx):
    try:
        return datetime.fromisoformat(str(fx.get('date')).replace('Z', '+00:00'))
    except Exception:
        return None


# ------------------------------------------------------------
# задачи
# ------------------------------------------------------------
def find_job(request=None, now=None):
    """Ищет ставки на матчи через 1–30 ч, где уже есть судья и линия Pinnacle. -> новых ставок."""
    from botcore import strategy_auto
    if not getattr(Config, 'CARDS_PAPER_ENABLED', True):
        return 0
    request = request or _api()
    now = now or datetime.now(timezone.utc)
    leagues = set(_leagues())
    added = 0
    with _lock:
        st = _load()
        for day in (now, now + timedelta(days=1)):
            data = request('/fixtures', {'date': day.strftime('%Y-%m-%d'), 'timezone': 'UTC'}) or {}
            for m in data.get('response') or []:
                fx, lg, teams = m.get('fixture') or {}, m.get('league') or {}, m.get('teams') or {}
                fid = fx.get('id')
                if not fid or str(fid) in st['done'] or lg.get('id') not in leagues:
                    continue
                if (fx.get('status') or {}).get('short') not in ('NS', 'TBD') or not fx.get('referee'):
                    continue
                kick = _kick(fx)
                if not kick or not WINDOW_H[0] <= (kick - now).total_seconds() / 3600 <= WINDOW_H[1]:
                    continue
                lines = parse_lines(request('/odds', {'fixture': fid, 'bet': BET_ID}))
                main = pinnacle_main(lines)
                if not main:
                    continue              # линии ещё нет — попробуем в следующий прогон
                hid = int((teams.get('home') or {}).get('id') or 0)
                aid = int((teams.get('away') or {}).get('id') or 0)
                st['done'][str(fid)] = now.strftime('%Y-%m-%d %H:%M')
                ta = team_avg(hid, aid, request)
                if ta is None:
                    continue
                line, pin_po = main
                reff = ref_effect(st, fx['referee'])
                mu = model_mean(ta, reff)
                entry = {'fid': fid, 'at': now.strftime('%Y-%m-%d %H:%M'), 'kickoff': kick.isoformat(),
                         'league_id': lg.get('id'), 'league': lg.get('name', ''),
                         'home': (teams.get('home') or {}).get('name', ''),
                         'away': (teams.get('away') or {}).get('name', ''),
                         'referee': ref_key(fx['referee']), 'ref_eff': round(reff, 3),
                         'ref_n': (st['referees'].get(ref_key(fx['referee'])) or [0, 0])[1],
                         'team_avg': round(ta, 3), 'mu': round(mu, 3), 'line': line,
                         'pin_p_over': round(pin_po, 4), 'pin_mu': round(implied_mean(line, pin_po), 3)}
                st['log'].append(entry)
                dec = decide(mu, line, lines)
                if not dec:
                    continue
                side, price, book, p, edge = dec
                inv = 'under' if side == 'over' else 'over'
                inv_price, inv_book = best_side(lines, line, inv)
                base = {k: entry[k] for k in ('fid', 'at', 'kickoff', 'league', 'home', 'away', 'referee',
                                              'line', 'mu', 'pin_mu')}
                if strategy_auto.mode('cards') != 'off':
                    st['picks'].append({**base, 'source': 'paper_cards', 'side': side, 'odds': price,
                                        'bookmaker': book, 'p_model': round(p, 4), 'edge': round(edge * 100, 1)})
                    added += 1
                    strategy_auto.push('cards', _push_text(entry, side, price, book))
                if inv_price > 1.0 and strategy_auto.mode('cards_inv') != 'off':
                    st['picks'].append({**base, 'source': 'paper_cards_inv', 'side': inv, 'odds': inv_price,
                                        'bookmaker': inv_book, 'p_model': round(1 - p, 4)})
                    strategy_auto.push('cards_inv', _push_text(entry, inv, inv_price, inv_book))
        _save(st)
    if added:
        logger.info(f"🟨 Карточки: новых бумажных ставок {added}")
    return added


def _push_text(entry, side, price, book):
    return (f"{entry['home']} – {entry['away']} ({entry['league']})\n"
            f"Жёлтые: {'ТБ' if side == 'over' else 'ТМ'} {entry['line']} @ {price} ({book or '—'})")


def close_job(request=None, now=None):
    """Закрывающая линия Pinnacle за ≤ 20 мин до старта. -> число закрытых матчей."""
    request = request or _api()
    now = now or datetime.now(timezone.utc)
    n = 0
    with _lock:
        st = _load()
        todo = {}
        for p in st['picks']:
            if p.get('clv') is not None or p.get('close_missing'):
                continue
            kick = datetime.fromisoformat(p['kickoff'])
            mins = (kick - now).total_seconds() / 60
            if 0 <= mins <= CLOSE_MIN:
                todo.setdefault(p['fid'], []).append(p)
            elif mins < 0:
                p['close_missing'] = True     # не успели снять — без CLV
        for fid, ps in todo.items():
            main = pinnacle_main(parse_lines(request('/odds', {'fixture': fid, 'bet': BET_ID})))
            if not main:
                continue
            c_line, c_po = main
            c_mu = implied_mean(c_line, c_po)
            for p in ps:
                po = c_po if c_line == p['line'] else p_over(c_mu, p['line'])
                pf = po if p['side'] == 'over' else 1 - po
                p.update(close_line=c_line, close_mu=round(c_mu, 3), close_p=round(pf, 4),
                         clv=round((p['odds'] * pf - 1) * 100, 2))
            n += 1
        _save(st)
    return n


def settle_job(request=None, now=None):
    """Результаты ставок + обновление статистики судей и средних лиг по сыгранным матчам."""
    request = request or _api()
    now = now or datetime.now(timezone.utc)
    leagues = set(_leagues())
    with _lock:
        st = _load()
        # 1) судьи: все сыгранные матчи лиг за последние 2 дня, ещё не учтённые
        upd = st.get('updated_to') or ''
        fin = {}
        for day in (now - timedelta(days=1), now):
            data = request('/fixtures', {'date': day.strftime('%Y-%m-%d'), 'timezone': 'UTC'}) or {}
            for m in data.get('response') or []:
                fx = m.get('fixture') or {}
                if ((m.get('league') or {}).get('id') in leagues
                        and (fx.get('status') or {}).get('short') in ('FT', 'AET', 'PEN')
                        and str(fx.get('date') or '') > upd):
                    fin[int(fx['id'])] = m
        pend = {int(p['fid']) for p in st['picks'] if p.get('result') is None
                and datetime.fromisoformat(p['kickoff']) < now - timedelta(hours=2)}
        stats = _by_ids(set(fin) | pend, request) if (fin or pend) else {}
        newest = upd
        for fid, m in sorted(fin.items(), key=lambda kv: str((kv[1].get('fixture') or {}).get('date'))):
            sm = stats.get(fid)
            yc = _yellows(sm) if sm else {}
            if len(yc) != 2:
                continue
            lid = str((m.get('league') or {}).get('id'))
            ty = sum(y for y, _ in yc.values())
            lm = float(st['league_mean'].get(lid, ty))
            ref = ref_key((m.get('fixture') or {}).get('referee'))
            if ref:
                s, n = st['referees'].get(ref, [0.0, 0])
                st['referees'][ref] = [round(s + ty - lm, 2), n + 1]
            st['league_mean'][lid] = round(lm + (ty - lm) / 300, 4)
            newest = max(newest, str(m['fixture']['date']))
        st['updated_to'] = newest
        # 2) результаты бумажных ставок: жёлтые + красные
        for p in st['picks']:
            if p.get('result') is not None:
                continue
            sm = stats.get(int(p['fid']))
            if not sm or ((sm.get('fixture') or {}).get('status') or {}).get('short') not in ('FT', 'AET', 'PEN'):
                continue
            yc = _yellows(sm)
            if len(yc) != 2:
                continue
            total = sum(y + r for y, r in yc.values())
            win = total > p['line'] if p['side'] == 'over' else total < p['line']
            p.update(cards=total, result='win' if win else 'loss',
                     profit=round(p['odds'] - 1 if win else -1.0, 3))
        _save(st)


def run_job(request=None, now=None):
    """Один прогон раз в 10 мин: закрытие каждый раз, поиск и расчёт — раз в 30 мин."""
    now = now or datetime.now(timezone.utc)
    close_job(request, now)
    if now.minute % 30 < 10:
        find_job(request, now)
        settle_job(request, now)


# ------------------------------------------------------------
# отчёт
# ------------------------------------------------------------
def summary(picks=None):
    picks = _load()['picks'] if picks is None else picks
    out = {}
    for src in NAMES:
        sub = [p for p in picks if p.get('source') == src]
        clv = [p['clv'] for p in sub if p.get('clv') is not None]
        st = [p for p in sub if p.get('result') in ('win', 'loss')]
        out[src] = {'name': NAMES[src], 'n': len(sub), 'n_clv': len(clv),
                    'avg_clv': round(sum(clv) / len(clv), 2) if clv else None,
                    'n_settled': len(st), 'wins': sum(1 for p in st if p['result'] == 'win'),
                    'roi': round(sum(p['profit'] for p in st) / len(st) * 100, 2) if st else None}
    return out


def report_lines():
    """Строки для еженедельного CLV-отчёта."""
    out = []
    for s in summary().values():
        if not s['n']:
            continue
        clv = f"{s['avg_clv']:+.1f}%" if s['avg_clv'] is not None else '—'
        roi = f"{s['roi']:+.1f}%" if s['roi'] is not None else '—'
        out.append(f"• {s['name']}: {s['n']} ст. | CLV {clv} ({s['n_clv']}) | ROI {roi} ({s['n_settled']})")
    return out


def recent_map(days=4):
    """Карточки для всех разобранных матчей за последние дни: {fixture_id: ...}."""
    d = _load()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%d')
    return by_fixture([e['fid'] for e in d['log'] if str(e.get('at', '')) >= cutoff], d)


def recent(limit=50):
    d = _load()
    return {'summary': summary(d['picks']), 'picks': d['picks'][-limit:][::-1], 'log': d['log'][-limit:][::-1],
            'target': TARGET}


def by_fixture(fixture_ids, state=None):
    """{fixture_id: {линия, модель, судья, ставка, инверсия}} для карточек матчей в приложении."""
    want = {int(f) for f in fixture_ids or [] if str(f or '').isdigit()}
    if not want:
        return {}
    d = state or _load()
    out = {}
    for e in d['log']:
        fid = int(e.get('fid') or 0)
        if fid in want:
            out[fid] = {k: e.get(k) for k in ('line', 'mu', 'pin_mu', 'pin_p_over', 'referee', 'ref_eff', 'ref_n',
                                               'team_avg', 'at')}
            out[fid]['p_model_over'] = round(p_over(e['mu'], e['line']), 4) if e.get('mu') and e.get('line') else None
    for p in d['picks']:
        fid = int(p.get('fid') or 0)
        if fid in out:
            key = 'pick' if p.get('source') == 'paper_cards' else 'inv'
            out[fid][key] = {k: p.get(k) for k in ('side', 'line', 'odds', 'bookmaker', 'edge', 'p_model', 'clv',
                                                    'close_line', 'cards', 'result')}
    return out
