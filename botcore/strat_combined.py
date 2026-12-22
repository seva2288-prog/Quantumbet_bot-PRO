# ============================================================
# botcore/strat_combined.py — Сводный поиск матчей (find_top_matches_with_tm25) и скоринг
# (часть бывшего main.py; порядок модулей см. main.py)
# ============================================================
import sys
import os
import copy
import requests
import time
import json
import logging
import random
import math
import functools
import zipfile
import shutil
import itertools
import tempfile
import hmac
import hashlib
from datetime import datetime, timedelta, timezone
from threading import Lock, RLock, Thread
from collections import defaultdict
from flask import Flask, request, jsonify, send_from_directory, render_template
from apscheduler.schedulers.background import BackgroundScheduler

from app.config import Config
from app.database.storage import storage
from app.telegram.handlers import handlers
from app.utils.logger import setup_logging, get_logger
from app.scheduler import start_scheduler
from app.llm import (
    llm_analyze_match,
    llm_analyze_batch,
    llm_generate_reason,
    llm_pick_best,
)


from botcore.common import *  # noqa: F401,F403
from botcore.football_api import *  # noqa: F401,F403
from botcore.autobet import *  # noqa: F401,F403
from botcore.simulator import *  # noqa: F401,F403
from botcore.analysis import *  # noqa: F401,F403
from botcore.odds_matches import *  # noqa: F401,F403
from botcore.strat_top import *  # noqa: F401,F403
from botcore.strat_value import *  # noqa: F401,F403
from botcore.lm_helpers import *  # noqa: F401,F403
from botcore.strat_lm import *  # noqa: F401,F403
from botcore.results import *  # noqa: F401,F403
from botcore import odds_age, strategy_auto

__all__ = [
    'calc_match_score',
    'get_score_threshold',
    'get_score_weights',
    'find_top_matches_with_tm25',
    'find_market_picks',
    'find_probable_picks',
    'update_pending_bets',
]


# ============================================================
# ★ v23.7: SCORE-BASED ФИЛЬТР (Без изменений)
# ============================================================
def calc_match_score(ev, prob, odds, clv_mult=1.0, total_xg=0):
    """Считает общий score матча для Score-based фильтра."""
    score = 0.0
    score += min(max(ev, 0), 50) * 0.4
    if prob >= 40:
        if prob <= 70:
            prob_score = (prob - 40) / 30 * 100
        elif prob <= 80:
            prob_score = 100
        else:
            prob_score = max(0, 100 - (prob - 80) * 3)
        score += prob_score * 0.3
    score += clv_mult * 20
    if total_xg > 0:
        if 2.0 <= total_xg <= 3.0:
            xg_score = 100
        elif total_xg < 2.0:
            xg_score = max(0, (total_xg - 1.0) / 1.0 * 100)
        else:
            xg_score = max(0, 100 - (total_xg - 3.0) * 50)
        score += xg_score * 0.1
    if 1.6 <= odds <= 2.2:
        score += 5
    elif odds < 1.5 or odds > 3.0:
        score -= 5
    return round(score, 1)


def get_score_threshold(source='70_percent'):
    thresholds = {
        '70_percent': 7.0,
        'value': 6.5,
        'btts': 6.0,
        'tm25_premium': 7.5,
        'tm25_standard': 6.5,
        'line_movement': 5.0,
        'stats': 5.0,
    }
    return thresholds.get(source, 7.0)


def get_score_weights(source='70_percent'):
    weights = {
        '70_percent': {'ev': 0.4, 'prob': 0.3, 'clv': 0.2, 'xg': 0.1},
        'value': {'ev': 0.5, 'prob': 0.2, 'clv': 0.2, 'xg': 0.1},
        'btts': {'ev': 0.4, 'prob': 0.35, 'clv': 0.15, 'xg': 0.1},
        'tm25_premium': {'ev': 0.35, 'prob': 0.35, 'clv': 0.2, 'xg': 0.1},
        'tm25_standard': {'ev': 0.4, 'prob': 0.3, 'clv': 0.2, 'xg': 0.1},
        'line_movement': {'ev': 0, 'prob': 0, 'clv': 0, 'xg': 0},
        'stats': {'ev': 0.5, 'prob': 0.3, 'clv': 0.1, 'xg': 0.1},
    }
    return weights.get(source, {'ev': 0.4, 'prob': 0.3, 'clv': 0.2, 'xg': 0.1})


# ============================================================
# КОМБИНИРОВАННЫЙ ПОИСК
# ============================================================
@timing_decorator()
def find_top_matches_with_tm25(matches):
    logger.info("=" * 60)
    logger.info("🎯 СТРАТЕГИИ: LINE MOVEMENT + рыночные (value, ТМ 2.5, top)")
    logger.info("=" * 60)

    # 1. Запускаем ТОЛЬКО поиск движения линии
    # ★★★ ФИКС: Делаем снимки ПЕРЕД запуском LM ★★★
    try:
        logger.info("📸 [PRE-LM-FIX] Принудительный вызов снимков...")
        
        # ★ Передаем ТОЛЬКО те матчи, которые нашли сейчас
        with cache_lock:
            cache = storage.load_cache()
            fresh_matches = cache.get('top_matches', [])
            
        snapshot_odds_for_upcoming(fresh_matches) # <-- Передаем аргумент!
        
    except Exception as e:
        logger.error(f"❌ [PRE-LM-FIX] Ошибка: {e}")
    # ★★★ КОНЕЦ ФИКСА ★★★

    try:
        # стратегии, которые автомат перевёл на бумагу или выключил, матч не занимают
        lm_matches = strategy_auto.split_picks(find_line_movement_matches(matches))
    except Exception as e:
        logger.error(f"❌ LINE MOVEMENT упал: {e}")
        lm_matches = []

    # 2. Рыночные стратегии: вероятность из линии Pinnacle без маржи, кэф — лучший реальный
    #    (botcore/market.py). Раньше они были написаны, но из /update не вызывались.
    market_picks = find_market_picks(matches, exclude=lm_matches)

    # 3. «Вероятные исходы»: самый вероятный исход матча (p ≥ 60%) с кэфом выше честного
    #    (botcore/probable.py) — по матчам, где других сигналов нет.
    try:
        probable_picks = strategy_auto.split_picks(
            find_probable_picks(matches, exclude=list(lm_matches) + market_picks))
    except Exception as e:
        logger.exception(f"❌ Вероятные исходы упали: {e}")
        probable_picks = []

    picks = list(lm_matches) + market_picks + probable_picks

    # 4. Сохраняем сигналы: кэш (Матчи/Live) + история (счёт после финала)
    #    + сигнал в Telegram + автоставки + учёт CLV.
    try:
        picks = _persist_lm_picks(picks)
    except Exception as e:
        logger.error(f"❌ Сохранение сигналов: {e}")

    # 5. Бумажные стратегии: запись в CLV-трекер; те, что автомат включил (botcore/strategy_auto.py),
    #    дают сигнал. После п. 4, чтобы на матч с уже выбранной ставкой второй сигнал не шёл.
    try:
        from botcore import paper
        paper.record_paper_picks(matches)
    except Exception as e:
        logger.exception(f"❌ Бумажные стратегии упали: {e}")
    try:
        from botcore import asian
        asian.record_picks(matches)
    except Exception as e:
        logger.exception(f"❌ Бумага «азиатские линии» упала: {e}")

    return picks


def _league_id(match):
    try:
        return int(((match or {}).get('league') or {}).get('id'))
    except (TypeError, ValueError):
        return None


def _kicked_off(match, now=None):
    """Матч уже начался: список матчей кэшируется, и статус NS в нём может быть старым."""
    try:
        kick = datetime.fromisoformat(str(match['fixture']['date']).replace('Z', '+00:00'))
    except (KeyError, TypeError, ValueError):
        return False
    return kick.tzinfo is not None and kick <= (now or datetime.now(timezone.utc))


def _with_fresh_odds(matches, now=None):
    """Матчи, по которым можно ставить: ещё не начались и линия не старше ODDS_MAX_AGE_MIN."""
    out, stale = [], 0
    for m in matches or []:
        if _kicked_off(m, now):
            continue
        fid = ((m or {}).get('fixture') or {}).get('id')
        fo = m.get('_preloaded_odds')
        if not fo and fid:
            fo = football_api.get_match_odds(fid)
            if fo:
                m = {**m, '_preloaded_odds': fo}
        if odds_age.is_stale(fo, now):
            stale += 1
            continue
        out.append(m)
    odds_age.last_skipped['stale'] = stale
    if stale:
        logger.info(f"🕒 Кэфы старше {Config.ODDS_MAX_AGE_MIN:.0f} мин: пропущено матчей {stale}")
    return out


def find_market_picks(matches, exclude=()):
    """top + value + ТМ 2.5 в рыночном режиме; по матчу одна ставка с наибольшим перевесом."""
    if not getattr(Config, 'MARKET_STRATEGIES_ENABLED', True):
        return []
    if not getattr(Config, 'MARKET_ANCHOR_ENABLED', False):
        # без привязки к рынку стратегии ставят по шаблонным кэфам (минус на бэктесте)
        logger.info("⏭️ Рыночные стратегии пропущены: MARKET_ANCHOR_ENABLED выключен")
        return []
    allowed = {int(x) for x in (getattr(Config, 'MARKET_LEAGUE_IDS', None) or [])}
    league_of = {((m or {}).get('fixture') or {}).get('id'): _league_id(m) for m in (matches or [])}
    if allowed:
        matches = [m for m in (matches or []) if _league_id(m) in allowed]
    matches = _with_fresh_odds(matches)
    logger.info(f"🎯 Рыночные стратегии: {len(matches)} матчей в лигах рынка со свежими кэфами")
    found = []
    for name, fn in (('value', find_value_matches),
                     ('ТМ 2.5', find_tm25_matches),
                     ('top', find_top_matches)):
        try:
            res = fn(matches) or []
            logger.info(f"🎯 [{name}] кандидатов: {len(res)}")
            found.extend(strategy_auto.split_picks(
                [m for m in res if (m.get('best_bet') or {}).get('market_anchored')]))
        except Exception as e:
            logger.exception(f"❌ Стратегия {name} упала: {e}")

    taken = {m.get('fixture_id') for m in exclude if m.get('fixture_id')}
    best = {}
    for m in found:
        fid = m.get('fixture_id')
        if not fid or fid in taken:
            continue
        if fid not in best or m['best_bet'].get('ev', 0) > best[fid]['best_bet'].get('ev', 0):
            best[fid] = m
    picks = sorted(best.values(), key=lambda m: m['best_bet'].get('ev', 0), reverse=True)
    limit = getattr(Config, 'MARKET_MAX_PICKS', 10)
    for m in picks:
        if m.get('league_id') in (None, '') and league_of.get(m.get('fixture_id')):
            m['league_id'] = league_of[m.get('fixture_id')]   # приложение фильтрует ставки по ID лиги
        m.pop('_preloaded_odds', None)
        m.pop('_preloaded_preds', None)
    logger.info(f"🎯 Рыночные стратегии: {len(found)} кандидатов, {len(best)} матчей, взято {min(limit, len(picks))}")
    return picks[:limit]


def find_probable_picks(matches, exclude=(), get_odds=None):
    """
    Стратегия «Вероятные исходы» (source='probable'): по каждому матчу лиг рынка —
    самый вероятный исход с p ≥ PROBABLE_MIN_PROB и кэфом выше честного на MARKET_MIN_EDGE+.
    К ставке прикладывается весь блок вероятных исходов (поле probable) для карточки.
    """
    if not getattr(Config, 'PROBABLE_BETS_ENABLED', True):
        return []
    from botcore import probable
    get_odds = get_odds or football_api.get_match_odds
    allowed = {int(x) for x in (getattr(Config, 'MARKET_LEAGUE_IDS', None) or [])}
    taken = {m.get('fixture_id') for m in exclude or () if m.get('fixture_id')}
    min_prob = float(getattr(Config, 'PROBABLE_MIN_PROB', 60)) / 100
    min_edge = float(getattr(Config, 'MARKET_MIN_EDGE', 2.0)) / 100
    max_edge = float(getattr(Config, 'MARKET_MAX_EDGE', 15.0)) / 100
    top_n = int(getattr(Config, 'PROBABLE_TOP_N', 5))
    try:
        bank = storage.load_bank()
    except Exception:
        bank = 0
    found, checked = [], 0
    for match in matches or []:
        fx = (match or {}).get('fixture') or {}
        fid = fx.get('id')
        lid = _league_id(match)
        if not fid or fid in taken or (allowed and lid not in allowed):
            continue
        if ((fx.get('status') or {}).get('short') or 'NS') not in ('NS', 'TBD'):
            continue
        try:
            fo = match.get('_preloaded_odds') or get_odds(fid)
        except Exception as e:
            logger.error(f"[probable] кэфы {fid}: {e}")
            continue
        if not fo or odds_age.is_stale(fo) or _kicked_off(match):
            continue
        checked += 1
        res = probable.probable_outcomes(fo, top_n=top_n, min_prob=min_prob,
                                         min_edge=min_edge, max_edge=max_edge)
        if not res['best']:
            continue
        teams = match.get('teams') or {}
        lg = match.get('league') or {}
        best_bet = probable.as_best_bet(res['best'])
        try:
            best_bet['stake'] = calculate_stake(bank=bank, prob_pct=best_bet['prob'], odds=best_bet['odds'])
        except Exception:
            best_bet['stake'] = 0
        try:
            country_name, country_flag = _get_country_flag(lid)
        except Exception:
            country_name, country_flag = lg.get('country', ''), ''
        found.append({
            'home': (teams.get('home') or {}).get('name', ''),
            'away': (teams.get('away') or {}).get('name', ''),
            'league': lg.get('name', ''), 'league_id': lid,
            'country': country_name, 'country_flag': country_flag,
            'fixture_id': fid, 'match_time': parse_match_time_to_msk(fx.get('date', '')),
            'bets': [best_bet], 'best_bet': best_bet,
            'probable': res['outcomes'],
            'source': 'probable', 'weather_reason': '',
        })
    found.sort(key=lambda m: (m['best_bet']['prob'], m['best_bet']['ev']), reverse=True)
    limit = int(getattr(Config, 'PROBABLE_MAX_PICKS', 10))
    logger.info(f"🎲 Вероятные исходы: проверено {checked} матчей, ставок {len(found)}, взято {min(limit, len(found))}")
    return found[:limit]


# ============================================================
# ОБНОВЛЕНИЕ PENDING (BATCH FIX)
# ============================================================
@timing_decorator()
def update_pending_bets():
    """
    Обновляет pending-ставки.
    ★ ФИКС: Делает один батч-запрос по дате вместо 100 запросов.
    """
    # старые П1/П2 с ничьей были записаны как возврат — исправляем (идемпотентно)
    fixed = 0
    try:
        from botcore.autobet import repair_1x2_pushes_storage
        fixed = repair_1x2_pushes_storage()
    except Exception as e:
        logger.error(f"repair_1x2_pushes: {e}")
    history = storage.load_history()
    updated = 0
    live_updated = 0
    
    # Группируем pending ставки по датам матчей
    pending_bets = [b for b in history if b.get('result') in ('pending', None)]
    if fixed:
        recalc_stats()
    if not pending_bets:
        return {'ft': 0, 'live': 0}
        
    dates_to_fetch = set()
    for bet in pending_bets:
        match_time = bet.get('match_time', '')
        if match_time and match_time != '?':
            try:
                dt = datetime.strptime(match_time, "%d.%m.%Y %H:%M")
                dates_to_fetch.add(dt.strftime('%Y-%m-%d'))
            except:
                pass
    
    if not dates_to_fetch:
        logger.warning("Нет валидных дат для обновления pending")
        return {'ft': 0, 'live': 0}
        
    # Запрашиваем результаты батчем по датам
    results_cache = {}
    for date_str in dates_to_fetch:
        try:
            # Используем /fixtures?date= (это один запрос вместо N)
            data = football_api._make_request('/fixtures', {'date': date_str, 'timezone': 'Europe/Moscow'})
            if data and data.get('response'):
                for f in data['response']:
                    fid = f.get('fixture', {}).get('id')
                    if fid:
                        results_cache[fid] = f
            logger.info(f"📥 Batch fetch: {len(data.get('response', []))} матчей на {date_str}")
        except Exception as e:
            logger.error(f"Batch fetch error {date_str}: {e}")

    # Теперь обновляем локально
    for bet in pending_bets:
        fid = bet.get('fixture_id')
        if not fid:
            continue
            
        f = results_cache.get(fid)
        if not f:
            continue
            
        status = f.get('fixture', {}).get('status', {})
        goals = f.get('goals', {})
        hg = goals.get('home')
        ag = goals.get('away')
        
        if hg is None or ag is None:
            continue
            
        status_short = status.get('short', 'NS')
        is_final = status_short in ('FT', 'AET', 'PEN', 'AWD', 'WO')
        is_live = status_short in ('1H', 'HT', '2H', 'ET', 'BT', 'P', 'INT', 'LIVE', 'SUSP')
        
        if is_live:
            bet['live_score'] = f"{hg}-{ag}"
            bet['live_status'] = status_short
            bet['live_minute'] = status.get('elapsed', 0)
            ht = f.get('score', {}).get('halftime', {}) or {}
            if ht.get('home') is not None:
                bet['live_halftime'] = f"{ht.get('home')}-{ht.get('away')}"
            live_updated += 1
            continue
            
        if is_final:
            result, profit = settle_bet(bet.get('bet', ''), hg, ag, float(bet.get('odds') or 0),
                                        float(bet.get('stake') or 0))
            if result != 'pending':
                bet['result'] = result
                bet['home_goals'] = hg
                bet['away_goals'] = ag
                ht = f.get('score', {}).get('halftime', {}) or {}
                if ht.get('home') is not None:
                    bet['halftime_home'] = ht.get('home')
                    bet['halftime_away'] = ht.get('away')
                    
                bet['profit'] = profit
                    
                for k in ['live_score', 'live_status', 'live_minute', 'live_halftime']:
                    bet.pop(k, None)
                updated += 1

    if updated > 0 or live_updated > 0:
        storage.save_history(history)
        if updated > 0:
            recalc_stats()
            
    logger.info(f"🔄 update_pending_bets (BATCH): FT={updated}, LIVE={live_updated}")
    return {'ft': updated, 'live': live_updated}
