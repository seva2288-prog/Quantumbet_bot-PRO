# -*- coding: utf-8 -*-
"""
Бумажные стратегии: ставки только записываются в CLV-трекер (без сигнала в Telegram,
без автоставок, без кэша «Матчи»), чтобы проверить закономерности на живых матчах.

Источник — широкий бэктест football-data.co.uk (22 лиги, 2012–2026, отбор на сезонах
до 21/22, проверка на 22/23–25/26 и на 2026 г.). Строгую поправку на множественные
сравнения кандидаты не прошли, поэтому только бумага:

  paper_nl_draw — Эредивизи, вероятность ничьей по рынку 15–25% (явный фаворит).
      Обучение +13% (1311 ставок), проверка +21% Pinnacle / +18% средний кэф (465),
      2026: +10% средний (179). ~130 ставок за сезон.
  paper_pt_home — Португалия, хозяева с вероятностью победы ≥ 75%.
      Обучение +5.8% (329), проверка +5.5% / Max +8.4% (148), 2026: +3.8% (37).

Вероятность — линия Pinnacle без маржи (иначе медиана букмекеров), кэф — лучший реальный.
"""
import logging

from app.config import Config
from botcore import market, odds_age

logger = logging.getLogger(__name__)

# source -> (ID лиги API-Football, ставка, мин. вероятность, макс. вероятность)
RULES = {
    'paper_nl_draw': (88, 'X', 0.15, 0.25),
    'paper_pt_home': (94, 'П1', 0.75, 1.0),
}
NAMES = {'paper_nl_draw': 'Бумага: ничья Эредивизи', 'paper_pt_home': 'Бумага: гранды Португалии дома',
         'paper_dc_pair': 'Бумага: пары двойного шанса', 'paper_late_value': 'Бумага: поздний скан (за 3 ч)'}


def is_paper(source):
    return str(source or '').startswith('paper_')


def evaluate(league_id, odds_data):
    """-> [(source, selection, prob, odds, bookmaker)] по правилам, которые сработали."""
    out = []
    rules = [(s, r) for s, r in RULES.items() if r[0] == league_id]
    if not rules:
        return out
    fair = market.fair_probabilities(odds_data)
    if '1x2' not in fair:
        return out
    for source, (_, sel, lo, hi) in rules:
        mkt, parts, price_key = market.SELECTIONS[sel]
        p = sum(fair[mkt]['probs'][k] for k in parts)
        if not lo <= p <= hi:
            continue
        odds, bookmaker = market.best_price(odds_data, price_key)
        if odds > 1.0:
            out.append((source, sel, p, odds, bookmaker))
    return out


def record_paper_picks(matches, get_odds=None, record=None, parse_time=None):
    """Проверяет матчи лиг из RULES и пишет сработавшие ставки в CLV-трекер. -> число новых записей."""
    if not getattr(Config, 'PAPER_STRATEGIES_ENABLED', True):
        return 0
    from botcore import strategy_auto
    if get_odds is None:
        from botcore.football_api import football_api   # экземпляр клиента, не модуль
        get_odds = football_api.get_match_odds
    record = record or strategy_auto.submit          # режим (бумага / реальная / выкл) решает strategy_auto
    if parse_time is None:
        from botcore.common import parse_match_time_to_msk as parse_time
    leagues = {r[0] for r in RULES.values()}
    added = checked = 0
    for match in matches or []:
        fx = (match or {}).get('fixture') or {}
        lg = (match or {}).get('league') or {}
        fid = fx.get('id')
        try:
            lid = int(lg.get('id'))
        except (TypeError, ValueError):
            continue
        if not fid or lid not in leagues:
            continue
        if ((fx.get('status') or {}).get('short') or 'NS') not in ('NS', 'TBD'):
            continue
        try:
            fo = match.get('_preloaded_odds') or get_odds(fid)
        except Exception as e:
            logger.error(f"[paper] кэфы {fid}: {e}")
            continue
        if not fo or odds_age.is_stale(fo):
            continue
        checked += 1
        teams = match.get('teams') or {}
        for source, sel, p, odds, bookmaker in evaluate(lid, fo):
            pick = {'fixture_id': fid, 'home': (teams.get('home') or {}).get('name', ''),
                    'away': (teams.get('away') or {}).get('name', ''), 'league': lg.get('name', ''), 'league_id': lid,
                    'match_time': parse_time(fx.get('date', ''))}
            bb = {'type': market.BET_TYPE[sel], 'label': sel, 'odds': odds, 'bookmaker': bookmaker,
                  'prob': round(p * 100, 1)}
            if record(pick, source=source, best_bet=bb):
                added += 1
    logger.info(f"📝 Бумажные стратегии: проверено {checked} матчей, новых записей {added}")
    return added
