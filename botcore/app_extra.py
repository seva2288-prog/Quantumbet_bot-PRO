# -*- coding: utf-8 -*-
"""
Лучший кэф по конторам (с равными рынками) и сводка бумажных стратегий для приложения.

Равные рынки (одинаковый расчёт на основное время):
    П1  = фора хозяев −0.5      П2 = фора гостей −0.5
    1Х  = фора хозяев +0.5      Х2 = фора гостей +0.5
Иногда на форе кэф выше, чем на П1 или двойном шансе у той же или другой конторы.
"""
from statistics import median

from botcore import market
from botcore.common import logger

# исход -> [(ключ в all_bookmakers, подпись рынка)]
EQUIVALENTS = {
    'П1': [('home', 'П1'), ('ah_h_m05', 'Фора 1 (−0.5)')],
    'X': [('draw', 'Х')],
    'П2': [('away', 'П2'), ('ah_a_m05', 'Фора 2 (−0.5)')],
    '1X': [('1x', '1Х'), ('ah_h_p05', 'Фора 1 (+0.5)')],
    'X2': [('x2', 'Х2'), ('ah_a_p05', 'Фора 2 (+0.5)')],
    '12': [('12', '12')],
    'ТБ 2.5': [('over25', 'ТБ 2.5')],
    'ТМ 2.5': [('under25', 'ТМ 2.5')],
    'ОБЗ': [('btts_yes', 'ОБЗ да')],
    'ОБЗ нет': [('btts_no', 'ОБЗ нет')],
}
ROWS_PER_SELECTION = 6


def best_odds(odds_data, stale_ratio=market.STALE_RATIO):
    """-> {'selections': [{selection, prob, fair_odds, source, best, rows[], edge}], ...}"""
    books = (odds_data or {}).get('all_bookmakers') or {}
    fair = market.fair_probabilities(odds_data, markets={**market.MARKETS, **market.EXTRA_MARKETS})
    out = []
    for sel, variants in EQUIVALENTS.items():
        quotes = []
        for bm, data in books.items():
            for key, label in variants:
                o = float((data or {}).get(key) or 0)
                if o > 1.0:
                    quotes.append({'bm': bm, 'market': label, 'odds': round(o, 3),
                                   'equivalent': key != variants[0][0], 'sharp': market._is_sharp(bm)})
        if not quotes:
            continue
        quotes.sort(key=lambda q: -q['odds'])
        # явно устаревший верх (выше медианы остальных на 15%+) помечаем и не берём лучшим
        for i, q in enumerate(quotes):
            rest = [x['odds'] for x in quotes[i + 1:]]
            q['stale'] = len(rest) >= 2 and q['odds'] > median(rest) * stale_ratio
            if not q['stale']:
                break
        best = next((q for q in quotes if not q.get('stale')), None)
        mkt, parts, _ = market.ALL_SELECTIONS[sel]
        p = sum(fair[mkt]['probs'][k] for k in parts) if mkt in fair else None
        item = {'selection': sel, 'rows': quotes[:ROWS_PER_SELECTION], 'n_quotes': len(quotes),
                'best': best,
                'prob': round(p * 100, 1) if p else None,
                'fair_odds': round(1 / p, 3) if p else None,
                'source': fair[mkt]['source'] if mkt in fair else None,
                'edge': round((p * best['odds'] - 1) * 100, 2) if p and best else None}
        # кэф на равном рынке выше, чем на основном
        main = [q for q in quotes if not q['equivalent'] and not q.get('stale')]
        eq = [q for q in quotes if q['equivalent'] and not q.get('stale')]
        if main and eq and eq[0]['odds'] > main[0]['odds']:
            item['equivalent_better'] = round((eq[0]['odds'] / main[0]['odds'] - 1) * 100, 1)
        out.append(item)
    return {'selections': out, 'bookmakers': len(books)}


def best_odds_for_fixture(fixture_id, fetch=None):
    from botcore import app_tools
    data = app_tools._fixture_odds(int(fixture_id), fetch)
    if not data:
        return {'error': 'у матча пока нет линии у букмекеров'}
    return best_odds(data)


# ------------------------------------------------------------
# бумажные стратегии
# ------------------------------------------------------------
PAPER = {
    'paper_nl_draw': {'name': 'Ничья в Эредивизи', 'target': 50,
                      'rule': 'Эредивизи, вероятность ничьей по Pinnacle 15–25% (явный фаворит). Ставка: Х.',
                      'backtest': 'Бэктест: +21% на проверке (465 ставок), +10% в 2026 (179).'},
    'paper_pt_home': {'name': 'Гранды Португалии дома', 'target': 30,
                      'rule': 'Португалия, хозяева с вероятностью победы от 75%. Ставка: П1.',
                      'backtest': 'Бэктест: +5.5% на проверке (148 ставок), +3.8% в 2026 (37).'},
    'paper_lineup': {'name': 'Составы: против ротации', 'target': 50,
                     'rule': 'У одной команды нет на 3+ игроков основы больше, чем у другой. Ставка: П команды с меньшей ротацией.',
                     'backtest': 'Проверяется только вживую: на истории составов нет.'},
    'paper_lineup_inv': {'name': 'Составы: инверсия', 'target': 50,
                         'rule': 'То же условие, ставка на команду с большей ротацией.',
                         'backtest': 'Контроль к «против ротации».'},
    'paper_late_value': {'name': 'Поздний скан (за 3 ч)', 'target': 50,
                         'rule': 'За 3 часа до начала: кэф конторы выше честной цены Pinnacle на 2–15%. Ставка: этот исход.',
                         'backtest': 'Бэктест: ближе к закрытию перевес мягких контор больше; средние лиги +5–7%, низшие +3.5–4.7% ROI.'},
    'paper_asian_ah': {'name': 'Азиатская фора', 'target': 50,
                       'rule': 'Лиги рыночных стратегий, любая линия форы (±0.25, ±0.75, ±1 …): кэф конторы выше '
                               'честной цены Pinnacle на той же линии на 2–15%. Одна ставка на матч.',
                       'backtest': 'Бэктест 19/20–25/26: Bet365 ROI +11.6% / +6.9%, CLV +5.0% / +2.0%; '
                                   'инверсия в минусе.'},
    'paper_asian_tot': {'name': 'Азиатские тоталы', 'target': 50,
                        'rule': 'То же правило на тоталах 2, 2.25, 2.75, 3 … (кроме 2.5 — его берут '
                                'рыночные стратегии). Одна ставка на матч.',
                        'backtest': 'Истории нет: проверяем только вживую.'},
    'paper_dc_pair': {'name': 'Пары двойного шанса', 'target': 50,
                      'rule': 'Оба исхода пары (П2+Х2 или П1+1Х) сдвинулись в одну сторону на 1%+. Ставка: обе ноги.',
                      'backtest': 'Вживую до 20.12: 110 ставок, CLV −5.7%, ROI −14%. Переведена в бумагу.'},
}
CLV_GOOD = 1.0     # средний CLV, % — кандидат в реальные ставки


def verdict(stats, target):
    n = stats['n_clv']
    if n < target:
        return 'wait', f'Ждём: {n} из {target} ставок с CLV'
    if stats['avg_clv'] is not None and stats['avg_clv'] >= CLV_GOOD and (stats['beat'] or 0) > 50:
        return 'good', f"Кандидат в реальные ставки: CLV {stats['avg_clv']:+.2f}%"
    if stats['avg_clv'] is not None and stats['avg_clv'] < 0:
        return 'bad', f"Отключить: CLV {stats['avg_clv']:+.2f}%, рынок не отстаёт"
    return 'neutral', 'Перевес не доказан: продлить ещё на столько же ставок'


def paper_summary(limit=30):
    from botcore import clv_tracker
    from botcore.app_tools import _agg
    try:
        with clv_tracker._conn() as c:
            rows = [dict(r) for r in c.execute(
                "SELECT id, created_at, source, fixture_id, home, away, league, kickoff_utc, selection,"
                " odds_taken, bookmaker, close_odds, clv, close_final, result, profit"
                " FROM clv_picks WHERE source LIKE 'paper\\_%' ESCAPE '\\' ORDER BY id DESC")]
    except Exception as e:
        logger.error(f"paper_summary: {e}")
        rows = []
    out = []
    for src, meta in PAPER.items():
        sub = [r for r in rows if r['source'] == src]
        s = _agg(sub)
        settled = [r for r in sub if r['result'] in ('win', 'loss', 'push')]
        s['profit'] = round(sum(r['profit'] or 0 for r in settled), 2)
        s['wins'] = sum(1 for r in settled if r['result'] == 'win')
        code, text = verdict(s, meta['target'])
        out.append({'source': src, **meta, **s, 'progress': min(100, round(s['n_clv'] / meta['target'] * 100)),
                    'verdict': code, 'verdict_text': text, 'recent': sub[:limit]})
    return {'strategies': out}


def lineup_matches(limit=40):
    """Журнал «Составов» с CLV бумажных ставок по матчу."""
    from botcore import clv_tracker, lineups
    log = list(reversed(lineups.recent_log(limit)))
    fids = [int(e['fid']) for e in log if e.get('fid')]
    picks = {}
    if fids:
        try:
            with clv_tracker._conn() as c:
                q = ("SELECT fixture_id, source, selection, odds_taken, bookmaker, clv, result FROM clv_picks"
                     f" WHERE fixture_id IN ({','.join('?' * len(fids))}) AND source LIKE 'paper\\_lineup%' ESCAPE '\\'")
                for r in c.execute(q, fids):
                    picks.setdefault(r['fixture_id'], []).append(dict(r))
        except Exception as e:
            logger.error(f"lineup_matches: {e}")
    for e in log:
        e['picks'] = picks.get(int(e.get('fid') or 0), [])
    return log


def lineup_picks(fixture_id):
    from botcore import clv_tracker
    try:
        with clv_tracker._conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT source, selection, odds_taken, bookmaker, clv, close_odds, result FROM clv_picks"
                " WHERE fixture_id=? AND source LIKE 'paper\\_lineup%' ESCAPE '\\'", (int(fixture_id),))]
    except Exception as e:
        logger.error(f"lineup_picks: {e}")
        return []
