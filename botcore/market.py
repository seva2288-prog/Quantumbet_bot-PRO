# -*- coding: utf-8 -*-
"""
Справедливая вероятность по рынку и выбор лучшей ставки по реальным коэффициентам.

Почему так (tools/backtest/README.md): на 5 330 матчах топ-лиг ни модель бота,
ни Dixon–Coles не точнее линии Pinnacle, а большой «EV» модели почти всегда её ошибка.
Поэтому вероятность исхода берётся из рынка:
  1. Pinnacle без маржи, если он есть в линии;
  2. иначе медиана справедливых вероятностей по всем букмекерам (нужно ≥ MIN_BOOKMAKERS).
Маржа снимается степенным методом: он точнее пропорционального на аутсайдерах
(log-loss 0.9650 против 0.9655 на тех же матчах) и не рисует ложный перевес на длинных коэффициентах.

Ставка = исход, где лучший коэффициент среди букмекеров выше справедливого:
  edge = p_fair × odds − 1,  MIN_EDGE ≤ edge ≤ MAX_EDGE.
Перевес выше MAX_EDGE почти всегда — устаревший или ошибочный коэффициент.
Если такого исхода нет, честный ответ: ставки с перевесом на этот матч нет.

Модуль без внешних зависимостей; вход — словарь коэффициентов из
FootballAPI._extract_best_odds (ключ all_bookmakers).
"""
from statistics import median

SHARP_BOOKMAKERS = ('pinnacle',)
MIN_BOOKMAKERS = 3
MIN_EDGE = 0.02
MAX_EDGE = 0.15
STALE_RATIO = 1.15   # коэффициент выше медианы остальных на 15%+ считаем устаревшим

# рынок -> исходы (ключи в all_bookmakers[bm])
MARKETS = {
    '1x2': ('home', 'draw', 'away'),
    'ou25': ('over25', 'under25'),
    'btts': ('btts_yes', 'btts_no'),
}

# ставка -> (рынок, исходы, сумма которых даёт вероятность, ключ коэффициента)
SELECTIONS = {
    'П1': ('1x2', ('home',), 'home'),
    'X': ('1x2', ('draw',), 'draw'),
    'П2': ('1x2', ('away',), 'away'),
    '1X': ('1x2', ('home', 'draw'), '1x'),
    'X2': ('1x2', ('draw', 'away'), 'x2'),
    'ТБ 2.5': ('ou25', ('over25',), 'over25'),
    'ТМ 2.5': ('ou25', ('under25',), 'under25'),
    'ОБЗ': ('btts', ('btts_yes',), 'btts_yes'),
    'ОБЗ нет': ('btts', ('btts_no',), 'btts_no'),
}

# Дополнительные исходы для блока «Вероятные исходы» (botcore/probable.py).
# В SELECTIONS их не добавляем: там список, по которому ищут перевес старые стратегии.
EXTRA_MARKETS = {
    'ou15': ('over15', 'under15'),
    'ou35': ('over35', 'under35'),
}
EXTRA_SELECTIONS = {
    '12': ('1x2', ('home', 'away'), '12'),
    'ТБ 1.5': ('ou15', ('over15',), 'over15'),
    'ТМ 1.5': ('ou15', ('under15',), 'under15'),
    'ТБ 3.5': ('ou35', ('over35',), 'over35'),
    'ТМ 3.5': ('ou35', ('under35',), 'under35'),
}
ALL_SELECTIONS = {**SELECTIONS, **EXTRA_SELECTIONS}

# совместимость с полем 'type' стратегий бота
BET_TYPE = {'П1': 'П1', 'X': 'draw', 'П2': 'П2', '1X': '1X', 'X2': 'X2',
            'ТБ 2.5': 'over', 'ТМ 2.5': 'under', 'ОБЗ': 'btts', 'ОБЗ нет': 'btts_no',
            '12': '12', 'ТБ 1.5': 'over15', 'ТМ 1.5': 'under15', 'ТБ 3.5': 'over35', 'ТМ 3.5': 'under35'}


def devig(odds, method='power'):
    """Справедливые вероятности из коэффициентов одного букмекера на один рынок."""
    if not odds or any(o is None or o <= 1.0 for o in odds):
        return None
    inv = [1.0 / o for o in odds]
    if sum(inv) <= 1.0 or method == 'proportional':
        s = sum(inv)
        return [x / s for x in inv]
    # степенной метод: p_i = inv_i ** k, sum p_i = 1
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        if sum(x ** k for x in inv) > 1.0:
            lo = k
        else:
            hi = k
    k = (lo + hi) / 2
    p = [x ** k for x in inv]
    s = sum(p)
    return [x / s for x in p]


def _is_sharp(name):
    n = (name or '').lower()
    return any(s in n for s in SHARP_BOOKMAKERS)


def fair_probabilities(odds_data, min_bookmakers=MIN_BOOKMAKERS, markets=None):
    """
    markets — словарь рынков (по умолчанию MARKETS; для доп. линий — {**MARKETS, **EXTRA_MARKETS}).
    -> {market: {'probs': {outcome: p}, 'source': 'Pinnacle' | 'consensus(N)'}}
    Рынки без надёжной оценки не попадают в ответ.
    """
    books = (odds_data or {}).get('all_bookmakers') or {}
    out = {}
    for market, outcomes in (markets or MARKETS).items():
        sharp = None
        per_book = []
        for name, bm in books.items():
            p = devig([float(bm.get(k) or 0) for k in outcomes])
            if p is None:
                continue
            per_book.append(p)
            if _is_sharp(name) and sharp is None:
                sharp = (name, p)
        if sharp:
            probs, source = sharp[1], sharp[0]
        elif len(per_book) >= min_bookmakers:
            med = [median(p[i] for p in per_book) for i in range(len(outcomes))]
            s = sum(med)
            probs, source = [x / s for x in med], f'consensus({len(per_book)})'
        else:
            continue
        out[market] = {'probs': dict(zip(outcomes, probs)), 'source': source}
    return out


# Равные рынки: азиатская фора ±0.5 = тот же исход 1X2/двойного шанса (без возврата).
# Конторы часто ставят на фору чуть выше: +0.3..0.7% к кэфу на истории (backtest/twin_prices).
EQUIVALENTS = {
    'home': (('ah_h_m05', 'фора 1 (−0.5)'),),
    'away': (('ah_a_m05', 'фора 2 (−0.5)'),),
    '1x': (('ah_h_p05', 'фора 1 (+0.5)'),),
    'x2': (('ah_a_p05', 'фора 2 (+0.5)'),),
}


def best_price(odds_data, key, stale_ratio=STALE_RATIO, equivalents=True):
    """Лучший коэффициент на исход среди букмекеров, без явно устаревших цен.
    С equivalents=True учитывается и равная фора ±0.5; если она выше основного рынка,
    к имени букмекера добавляется рынок: '1xBet · фора 1 (−0.5)'."""
    books = (odds_data or {}).get('all_bookmakers') or {}
    variants = ((key, None),) + (EQUIVALENTS.get(key, ()) if equivalents else ())
    quotes = []
    for name, bm in books.items():
        best = None
        for k, label in variants:
            o = float((bm or {}).get(k) or 0)
            if o > 1.0 and (best is None or o > best[0]):
                best = (o, name if label is None else f"{name} · {label}")
        if best:
            quotes.append(best)
    quotes.sort(reverse=True)
    while len(quotes) >= 3:
        rest = median(q for q, _ in quotes[1:])
        if quotes[0][0] <= rest * stale_ratio:
            break
        quotes.pop(0)
    return quotes[0] if quotes else (0.0, None)


def evaluate_selections(odds_data, model_probs=None):
    """Все исходы матча с справедливой вероятностью, лучшей ценой и перевесом."""
    fair = fair_probabilities(odds_data)
    rows = []
    for label, (market, parts, price_key) in SELECTIONS.items():
        if market not in fair:
            continue
        p = sum(fair[market]['probs'][k] for k in parts)
        odds, bookmaker = best_price(odds_data, price_key)
        if odds <= 1.0:
            continue
        row = {
            'label': label, 'type': BET_TYPE[label],
            'prob': round(p * 100, 1),
            'odds': odds, 'bookmaker': bookmaker,
            'fair_odds': round(1 / p, 3) if p > 0 else 0,
            'edge': round((p * odds - 1) * 100, 2),
            'prob_source': fair[market]['source'],
        }
        if model_probs and model_probs.get(label) is not None:
            row['model_prob'] = round(model_probs[label] * 100, 1)
        rows.append(row)
    rows.sort(key=lambda r: r['edge'], reverse=True)
    return rows


def pick_best_bet(odds_data, model_probs=None, min_edge=MIN_EDGE, max_edge=MAX_EDGE,
                  min_prob=0.0, max_prob=1.0):
    """
    Лучшая ставка на матч или None, если перевеса нет.
    min_prob/max_prob — ограничения на справедливую вероятность (0..1).
    """
    for row in evaluate_selections(odds_data, model_probs):
        e = row['edge'] / 100
        p = row['prob'] / 100
        if min_edge <= e <= max_edge and min_prob <= p <= max_prob:
            return row
    return None
