# -*- coding: utf-8 -*-
"""
«Вероятные исходы» матча: самые проходимые ставки и отметка, стоит ли ставить.

Бэктест (35 420 матчей, 16 лиг, 2019–2026, football-data.co.uk, кэфы Pinnacle):
  • вероятность Pinnacle без маржи откалибрована: исход с 75% проходит в ~75% случаев;
  • ставка на самый вероятный исход без учёта цены (p ≥ 70%) проходит в 79%, но ROI −4%:
    высокая проходимость сама по себе съедается маржой;
  • p ≥ 60% и лучший кэф выше честного на 2%+ (одна ставка на матч, самая вероятная):
    77% проходимость, средний кэф 1.39, ROI +5.4%, CLV +2.3%, плюс в каждом сезоне;
  • форма и удары в створ почти не добавляют точности сверх рынка — их в проценты не подмешиваем.

Поэтому блок показывает 3–5 самых вероятных исходов с честной вероятностью и лучшим кэфом,
а «ставка» (verdict='bet') — только у тех, где и вероятность, и цена проходят фильтр.

Если у букмекеров нет линии ТБ/ТМ 1.5, 3.5 или «обе забьют», вероятность считается из
рынка 1X2 + ТБ 2.5 (Пуассон; на истории ошибка 1–2 п.п.). Такие строки помечены derived
и ставкой не бывают: перевес в 2% меньше этой погрешности.
"""
import math

from botcore import market

MIN_PROB = 0.60
TOP_N = 5
LABEL_ORDER = list(market.ALL_SELECTIONS)

VERDICT_TEXT = {
    'bet': 'Ставка: вероятно и кэф выше честного',
    'low_price': 'Вероятно, но кэф ниже честного',
    'low_prob': 'Кэф хороший, но вероятность ниже порога',
    'suspicious': 'Перевес подозрительно большой: проверьте линию',
    'no_price': 'Нет кэфа у букмекеров',
    'info': 'Вероятность по расчёту, для справки',
}


def _poisson_cdf(k, lam):
    return sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(k + 1))


def _solve(f, target, lo, hi, it=60):
    """Корень монотонно возрастающей f на [lo, hi]."""
    for _ in range(it):
        mid = (lo + hi) / 2
        if f(mid) > target:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def derived_probabilities(p_home, p_away, p_over25, max_goals=10):
    """
    Пуассон, подогнанный под рынок: суммарный тотал T — из P(ТБ 2.5),
    разница сил — из P(П1) − P(П2). -> {'over15', 'over35', 'btts_yes', 'lambda_home', 'lambda_away'}.
    """
    p_over25 = min(max(p_over25, 0.02), 0.98)
    total = _solve(lambda t: 1 - _poisson_cdf(2, t), p_over25, 0.05, 8.0)

    def pmf(lam):
        return [math.exp(-lam) * lam ** k / math.factorial(k) for k in range(max_goals + 1)]

    def diff(s):
        lh, la = max((total + s) / 2, 0.01), max((total - s) / 2, 0.01)
        ph, pa = pmf(lh), pmf(la)
        win = sum(ph[i] * pa[j] for i in range(max_goals + 1) for j in range(max_goals + 1) if i > j)
        lose = sum(ph[i] * pa[j] for i in range(max_goals + 1) for j in range(max_goals + 1) if i < j)
        return win - lose

    s = _solve(diff, p_home - p_away, -total + 0.02, total - 0.02, it=40)
    lh, la = max((total + s) / 2, 0.01), max((total - s) / 2, 0.01)
    return {
        'over15': 1 - _poisson_cdf(1, total),
        'over35': 1 - _poisson_cdf(3, total),
        'btts_yes': (1 - math.exp(-lh)) * (1 - math.exp(-la)),
        'lambda_home': lh, 'lambda_away': la,
    }


def _fair(odds_data):
    fair = market.fair_probabilities(odds_data, markets={**market.MARKETS, **market.EXTRA_MARKETS})
    if '1x2' in fair and 'ou25' in fair:
        p = fair['1x2']['probs']
        d = derived_probabilities(p['home'], p['away'], fair['ou25']['probs']['over25'])
        for mkt, yes_key, no_key, val in (('ou15', 'over15', 'under15', d['over15']),
                                          ('ou35', 'over35', 'under35', d['over35']),
                                          ('btts', 'btts_yes', 'btts_no', d['btts_yes'])):
            if mkt not in fair:
                fair[mkt] = {'probs': {yes_key: val, no_key: 1 - val}, 'source': 'расчёт', 'derived': True}
    return fair


def probable_outcomes(odds_data, top_n=TOP_N, min_prob=MIN_PROB,
                      min_edge=market.MIN_EDGE, max_edge=market.MAX_EDGE):
    """
    -> {'outcomes': [...top_n самых вероятных...], 'best': строка с verdict='bet' или None}
    Строка: label, type, prob (%), fair_odds, odds, bookmaker, edge (%), prob_source, derived,
    verdict, verdict_text.
    """
    fair = _fair(odds_data)
    rows = []
    for label, (mkt, parts, price_key) in market.ALL_SELECTIONS.items():
        if mkt not in fair:
            continue
        p = sum(fair[mkt]['probs'][k] for k in parts)
        if p <= 0:
            continue
        odds, bookmaker = market.best_price(odds_data, price_key)
        derived = bool(fair[mkt].get('derived'))
        edge = (p * odds - 1) if odds > 1.0 else None
        if edge is None:
            verdict = 'no_price'
        elif edge > max_edge:
            verdict = 'suspicious'
        elif edge < min_edge:
            verdict = 'low_price'
        elif derived:
            verdict = 'info'
        elif p < min_prob:
            verdict = 'low_prob'
        else:
            verdict = 'bet'
        rows.append({
            'label': label, 'type': market.BET_TYPE[label],
            'prob': round(p * 100, 1), 'fair_odds': round(1 / p, 2),
            'odds': odds if odds > 1.0 else None, 'bookmaker': bookmaker,
            'edge': round(edge * 100, 1) if edge is not None else None,
            'prob_source': fair[mkt]['source'], 'derived': derived,
            'verdict': verdict, 'verdict_text': VERDICT_TEXT[verdict],
        })
    rows.sort(key=lambda r: (-r['prob'], LABEL_ORDER.index(r['label'])))
    best = next((r for r in rows if r['verdict'] == 'bet'), None)
    top = rows[:max(int(top_n), 1)]
    if best and best not in top:
        top.append(best)   # ставку показываем всегда, даже если она не в топе по вероятности
    return {'outcomes': top, 'best': best}


def as_best_bet(row):
    """Строка-ставка -> best_bet в формате стратегий бота (кэш, история, CLV, автоставки)."""
    return {
        'type': row['type'], 'label': row['label'],
        'prob': row['prob'], 'prob_calibrated': row['prob'],
        'ev': row['edge'], 'odds': row['odds'], 'stake': 0,
        'odds_updated': True, 'bookmaker': row['bookmaker'] or '—',
        'fair_odds': row['fair_odds'], 'prob_source': row['prob_source'],
        'market_anchored': True, 'odds_source': 'probable',
    }


def format_outcome_lines(outcomes):
    """Строки исходов для Telegram (HTML): ✅ — ставка, ▫️ — только вероятность."""
    import html as _html
    icon = {'bet': '✅', 'suspicious': '⚠️'}
    lines = []
    for r in outcomes or []:
        price = f" @ {r['odds']:.2f} ({_html.escape(str(r['bookmaker'] or '—'))})" if r.get('odds') else ''
        edge = f", перевес {r['edge']:+.1f}%" if r.get('edge') is not None else ''
        calc = ' · расчёт' if r.get('derived') else ''
        lines.append(f"{icon.get(r['verdict'], '▫️')} {_html.escape(r['label'])} — {r['prob']}%"
                     f" (честный {r['fair_odds']:.2f}){price}{edge}{calc}")
    return '\n'.join(lines)


def format_telegram(home, away, result):
    """Блок «Вероятные исходы» матча для Telegram (HTML)."""
    import html as _html
    lines = [f"🎲 <b>Вероятные исходы</b>: {_html.escape(str(home))} — {_html.escape(str(away))}",
             format_outcome_lines(result.get('outcomes'))]
    best = result.get('best')
    lines.append(f"\n🎯 Ставка: <b>{best['label']} @ {best['odds']:.2f}</b>" if best
                 else "\nСтавки нет: у вероятных исходов кэф не выше честного.")
    return '\n'.join(lines)
