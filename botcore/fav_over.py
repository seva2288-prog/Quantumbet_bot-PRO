# -*- coding: utf-8 -*-
"""
Бумага «Фаворит и ТБ растут вместе»: ТБ 2.5 перед матчем, если с первого замера линии Pinnacle
выросли и вероятность ТБ 2.5, и преимущество фаворита в ожидаемых голах.

Правило (пороги взяты по сезонам 19/20–21/22 и больше не подбираются):
  Δlogit P(ТБ 2.5) > FAV_OVER_MIN_TOTAL (0.095, это ~2.4 п.п.)
  Δ(голы фаворита − голы соперника) > FAV_OVER_MIN_SUP (0.125)
Фаворит — по первому замеру. Вероятности — Pinnacle без маржи, голы — Пуассон из 1X2 и ТБ 2.5.

Бэктест (project files backtest/higher_math/part2, 4077 матчей, лучший кэф перед матчем):
ROI +7.0% (19–22), +5.5% (22 – янв. 2026), +1.0% (2026); сезоны 25/26 и 26/27 в минусе.

Ставка берётся по последней линии перед матчем, поэтому CLV здесь ничего не говорит:
гипотеза в том, что ошибается сама закрывающая линия. Оценка только по ROI (strategy_auto, metric='roi').
"""
import math
from datetime import datetime, timedelta, timezone

from app.config import Config
from botcore import market, odds_age
from botcore.common import logger
from botcore.probable import derived_probabilities

SOURCE = 'paper_fav_over'
LABEL = 'ТБ 2.5'
# лиги бэктеста (football-data.co.uk); бот видит из них те, что есть в Config.LEAGUES
LEAGUE_IDS = frozenset((39, 40, 41, 42, 43, 179, 180, 183, 184, 78, 79, 135, 136, 140, 141, 61, 62,
                        88, 144, 94, 203, 197))
WINDOW_H = 4              # линия в API обновляется раз в ~4 часа: раньше последнее обновление не ждём
MIN_HISTORY_H = 12        # первый замер не позже чем за столько часов до матча, иначе движения не видно
WAIT_MARGIN_MIN = 20      # = шаг line_watch: после последнего обновления должна успеть пройти проверка


def _fair(prices):
    """(П1, Х, П2, ТБ, ТМ) Pinnacle -> (P(ТБ), преимущество хозяев в голах) или None."""
    p = market.devig([float(x or 0) for x in prices[:3]])
    t = market.devig([float(x or 0) for x in prices[3:5]])
    if not p or not t:
        return None
    d = derived_probabilities(p[0], p[2], t[0])
    return t[0], d['lambda_home'] - d['lambda_away']


def movement(first, last):
    """Движение между двумя замерами (П1, Х, П2, ТБ 2.5, ТМ 2.5) -> (Δlogit ТБ, Δпреимущества фаворита) или None."""
    a, b = _fair(first), _fair(last)
    if not a or not b:
        return None
    side = 1 if first[2] > first[0] else -1
    logit = lambda x: math.log(x / (1 - x))
    return logit(b[0]) - logit(a[0]), (b[1] - a[1]) * side


def first_prices(points, kick_ts):
    """Первый полный замер линии из line_watch, если он сделан не позже MIN_HISTORY_H до матча."""
    row = next((p for p in points or [] if len(p) >= 6 and all(p[1:6])), None)
    return row[1:6] if row and kick_ts - row[0] >= MIN_HISTORY_H * 3600 else None


def update_expected(kick_ts, now_ts):
    """До матча ещё будет обновление линии (расписание автопоиска привязано к ним) — подождать его."""
    msk = datetime(1970, 1, 1) + timedelta(seconds=now_ts + 3 * 3600)
    deadline = datetime(1970, 1, 1) + timedelta(seconds=kick_ts + 3 * 3600 - WAIT_MARGIN_MIN * 60)
    for hm in getattr(Config, 'AUTO_SEARCH_TIMES_MSK', None) or []:
        h, m = map(int, hm.split(':'))
        t = msk.replace(hour=h, minute=m, second=0, microsecond=0)
        if any(msk < x <= deadline for x in (t, t + timedelta(days=1))):
            return True
    return False


def check(rec, odds_data, now_ts, fetch=None, record=None):
    """Матч из line_watch: если условие выполнено на последней линии, пишет ставку. -> строка ставки или None."""
    kick = rec.get('ts') or 0
    if (not getattr(Config, 'FAV_OVER_ENABLED', True) or rec.get('fav_over')
            or rec.get('league_id') not in LEAGUE_IDS or not 0 < kick - now_ts <= WINDOW_H * 3600):
        return None
    first = first_prices(rec.get('points'), kick)
    if not first or update_expected(kick, now_ts):
        return None
    now = datetime.fromtimestamp(now_ts, timezone.utc)
    if odds_age.is_stale(odds_data, now):        # ответ по лиге бывает старой копией: спрашиваем матч отдельно
        if fetch is None:
            from botcore.clv_tracker import fetch_fixture_odds as fetch
        odds_data = fetch(rec['fid'], now)
        if not odds_data or odds_age.is_stale(odds_data, now):
            return None
    from botcore.line_watch import SELECTIONS, sharp_prices
    sharp = sharp_prices(odds_data)
    mv = movement(first, [sharp[1].get(k) for _, k in SELECTIONS]) if sharp else None
    if not mv or mv[0] <= Config.FAV_OVER_MIN_TOTAL or mv[1] <= Config.FAV_OVER_MIN_SUP:
        return None
    odds, book = market.best_price(odds_data, 'over25')
    if odds <= 1.0:
        return None
    p = market.fair_probabilities(odds_data)['ou25']['probs']['over25']
    row = {'type': market.BET_TYPE[LABEL], 'label': LABEL, 'odds': odds, 'bookmaker': book, 'prob': round(p * 100, 1)}
    if record is None:
        from botcore import strategy_auto
        record = strategy_auto.submit
    match = {'fixture_id': rec['fid'], 'home': rec.get('home'), 'away': rec.get('away'), 'league': rec.get('league'),
             'league_id': rec.get('league_id'),
             'match_time': (datetime(1970, 1, 1) + timedelta(seconds=kick + 3 * 3600)).strftime('%d.%m.%Y %H:%M')}
    if not record(match, source=SOURCE, best_bet=row):
        return None
    rec['fav_over'] = {'at': int(now_ts), 'odds': odds, 'book': book,
                       'd_total': round(mv[0], 3), 'd_sup': round(mv[1], 3)}
    logger.info(f"📝 Фаворит и ТБ растут: {rec.get('home')} – {rec.get('away')} {LABEL} @ {odds} ({book}), "
                f"Δтотал {mv[0]:+.3f}, Δфаворит {mv[1]:+.3f}")
    return row
