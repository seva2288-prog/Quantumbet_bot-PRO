# -*- coding: utf-8 -*-
"""
Экспериментальные лиги (Config.EXPERIMENT_LEAGUE_IDS): сейчас вторая лига Алжира.

Матчи, проверка кэфа, линия Pinnacle и лайв в приложении работают как у остальных лиг, а ставки
считаются отдельно, чтобы не менять выборки и итоги проверенных стратегий:
  exp_dz2      — до матча: те же правила, что у рыночных стратегий (value, ТМ 2.5, топ), а если они
                 ничего не нашли, «Вероятные исходы». Одна ставка на матч, учёт по CLV.
  exp_dz2_live — сигналы «Вероятных исходов» в лайве, учёт по ROI.
Обе начинают на бумаге; режим меняет strategy_auto (автомат по понедельникам или кнопка в «Бумаге»).
"""
import logging

from app.config import Config

logger = logging.getLogger(__name__)

SOURCE = 'exp_dz2'
LIVE_KEY = 'exp_dz2_live'


def league_ids():
    return sorted(int(x) for x in (getattr(Config, 'EXPERIMENT_LEAGUE_IDS', None) or []))


def is_experiment(league_id):
    try:
        return int(league_id) in league_ids()
    except (TypeError, ValueError):
        return False


def split(matches):
    """-> (матчи обычных лиг, матчи экспериментальных лиг)."""
    main, exp = [], []
    for m in matches or []:
        (exp if is_experiment(((m or {}).get('league') or {}).get('id')) else main).append(m)
    return main, exp


def record_picks(matches, find_market=None, find_probable=None, submit=None, recorded=None):
    """Ставки по экспериментальным лигам в отдельный счёт. -> число новых записей."""
    from botcore import strategy_auto
    ids = league_ids()
    if not ids or not matches or strategy_auto.mode(SOURCE) == 'off':
        return 0
    if find_market is None or find_probable is None:
        from botcore import strat_combined
        find_market = find_market or strat_combined.find_market_picks
        find_probable = find_probable or strat_combined.find_probable_picks
    submit = submit or strategy_auto.submit
    recorded = recorded or strategy_auto.recorded
    # один и тот же матч попадается в десятках поисков: вторую ставку на него не пишем
    fresh = [m for m in matches if not recorded(((m or {}).get('fixture') or {}).get('id'), SOURCE)]
    picks = find_market(fresh, leagues=ids)
    picks = picks + find_probable(fresh, exclude=picks, leagues=ids)
    added = sum(1 for p in picks if submit(p, source=SOURCE, best_bet=p['best_bet']))
    logger.info(f"🧪 Экспериментальные лиги: матчей {len(matches)}, новых записей {added}")
    return added
