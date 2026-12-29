# -*- coding: utf-8 -*-
"""
Экспериментальные лиги: вторая лига Алжира (Config.EXPERIMENT_LEAGUE_IDS) и список новых лиг
(Config.EXPERIMENT_WIDE_LEAGUE_IDS) — у каждой группы свой счёт.

Матчи, проверка кэфа, линия Pinnacle и лайв в приложении работают как у остальных лиг, а ставки
считаются отдельно, чтобы не менять выборки и итоги проверенных стратегий:
  exp_dz2, exp_new — до матча: те же правила, что у рыночных стратегий (value, ТМ 2.5, топ), а если они
                 ничего не нашли, «Вероятные исходы». Одна ставка на матч, учёт по CLV.
  exp_dz2_live, exp_new_live — сигналы «Вероятных исходов» в лайве, учёт по ROI.
Все начинают на бумаге; режим меняет strategy_auto (автомат по понедельникам или кнопка в «Бумаге»).
"""
import logging

from app.config import Config

logger = logging.getLogger(__name__)

GROUPS = {'exp_dz2': 'EXPERIMENT_LEAGUE_IDS', 'exp_new': 'EXPERIMENT_WIDE_LEAGUE_IDS'}


def group_ids(source):
    return sorted(int(x) for x in (getattr(Config, GROUPS[source], None) or []))


def league_ids():
    return sorted({x for s in GROUPS for x in group_ids(s)})


def group(league_id):
    """Счёт, к которому относится лига: 'exp_dz2', 'exp_new' или None (обычная лига)."""
    try:
        lid = int(league_id)
    except (TypeError, ValueError):
        return None
    return next((s for s in GROUPS if lid in group_ids(s)), None)


def is_experiment(league_id):
    return group(league_id) is not None


def rec_group(rec):
    """Группа записи лайв-журнала. exp=True писала первая версия (только вторая лига Алжира)."""
    e = rec.get('exp')
    return 'exp_dz2' if e is True else e or None


def split(matches):
    """-> (матчи обычных лиг, матчи экспериментальных лиг)."""
    main, exp = [], []
    for m in matches or []:
        (exp if is_experiment(((m or {}).get('league') or {}).get('id')) else main).append(m)
    return main, exp


def record_picks(matches, find_market=None, find_probable=None, submit=None, recorded=None):
    """Ставки по экспериментальным лигам, каждая группа в свой счёт. -> число новых записей."""
    from botcore import strategy_auto
    if find_market is None or find_probable is None:
        from botcore import strat_combined
        find_market = find_market or strat_combined.find_market_picks
        find_probable = find_probable or strat_combined.find_probable_picks
    submit = submit or strategy_auto.submit
    recorded = recorded or strategy_auto.recorded
    added = 0
    for source in GROUPS:
        ids = group_ids(source)
        # один и тот же матч попадается в десятках поисков: вторую ставку на него не пишем
        fresh = [m for m in matches or [] if ((m or {}).get('league') or {}).get('id') in ids
                 and not recorded(((m or {}).get('fixture') or {}).get('id'), source)]
        if not fresh or strategy_auto.mode(source) == 'off':
            continue
        picks = find_market(fresh, leagues=ids)
        picks = picks + find_probable(fresh, exclude=picks, leagues=ids)
        n = sum(1 for p in picks if submit(p, source=source, best_bet=p['best_bet']))
        logger.info(f"🧪 {source}: матчей без ставки {len(fresh)}, новых записей {n}")
        added += n
    return added
