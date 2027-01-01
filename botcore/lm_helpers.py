# ============================================================
# botcore/lm_helpers.py — Line Movement: лиги, снимки кэфов, фильтры вкладок, сохранение сигналов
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


from botcore import experiment, odds_age
from botcore.common import *  # noqa: F401,F403
from botcore.football_api import *  # noqa: F401,F403
from botcore.autobet import *  # noqa: F401,F403
from botcore.simulator import *  # noqa: F401,F403
from botcore.analysis import *  # noqa: F401,F403
from botcore.odds_matches import *  # noqa: F401,F403
from botcore.strat_top import *  # noqa: F401,F403
from botcore.strat_value import *  # noqa: F401,F403

__all__ = [
    '_LM_FIX_CACHE',
    '_LM_API_NAMES',
    '_lm_known_fixture_ids',
    'is_lm_item',
    'is_app_item',
    'app_filter',
    '_app_league_ids',
    'lm_filter',
    '_lm_snapshots_since',
    '_stats_from_history',
    '_LIVE_BATCH',
    '_fetch_live_batch',
    '_persist_lm_picks',
    '_lm_league_ids',
    '_lm_dates',
    '_lm_fixtures_for',
    'lm_collect_fixtures',
    'lm_take_snapshots',
    '_snapshot_lock',
    'snapshot_odds_for_upcoming',
    '_save_snapshot_from_odds',
    '_bm_odds_load',
]


# ============================================================
# ★ СНИМКИ КЭФОВ (LOCK + ЛИМИТ 30)
# ============================================================

# ============================================================
# ★ ФИЛЬТР «ТОЛЬКО ЛИГИ LINE MOVEMENT» для всех вкладок
# ============================================================
_LM_FIX_CACHE = {'ts': 0.0, 'ids': set()}


_LM_API_NAMES = {'premier league', 'super league 1', 'eredivisie', 'primeira liga',
                 'pro league', 'jupiler pro league', 'championship'}


def _lm_known_fixture_ids():
    """ID матчей LM-лиг, известных по снимкам (обновляется раз в минуту)."""
    now = time.time()
    if now - _LM_FIX_CACHE['ts'] > 60:
        try:
            ids = storage.get_lm_fixture_ids(_lm_league_ids())
        except Exception:
            ids = set()
        _LM_FIX_CACHE['ts'] = now
        _LM_FIX_CACHE['ids'] = ids
    return _LM_FIX_CACHE['ids']


def _item_in_leagues(rec, ids, known_fids=()):
    """Запись (матч/ставка/снимок/кандидат) относится к лигам ids?
    1) есть league_id -> строго по ID; 2) матч известен по снимкам LM-лиг;
    3) старые записи без ID -> по названию лиги (+страна, если указана)."""
    if not isinstance(rec, dict):
        return True
    lid = rec.get('league_id')
    if lid not in (None, ''):
        try:
            return int(lid) in ids
        except Exception:
            return False
    fid = rec.get('fixture_id')
    if fid and fid in known_fids:
        return True
    countries = {Config.LEAGUE_COUNTRY.get(l, ('', ''))[0] for l in ids} - {''}
    country = str(rec.get('country') or '').strip()
    if country and country not in countries:
        return False
    name = str(rec.get('league') or '').strip().lower()
    allowed = set(_LM_API_NAMES) | {str(Config.LEAGUE_NAMES.get(l, '')).lower() for l in ids}
    allowed.discard('super league')          # неоднозначно (Греция/Швейцария/Китай)
    allowed.discard('')
    if name in allowed:
        return True
    return name == 'super league' and country in countries


def is_lm_item(rec):
    """Запись относится к лигам Line Movement (7 лиг)?"""
    if not isinstance(rec, dict):
        return True
    return _item_in_leagues(rec, set(_lm_league_ids()), _lm_known_fixture_ids())


def lm_filter(items):
    return [x for x in (items or []) if is_lm_item(x)]


def _app_league_ids():
    """Лиги приложения: Line Movement + рыночные стратегии + экспериментальные."""
    market = getattr(Config, 'MARKET_LEAGUE_IDS', None) or getattr(Config, 'LEAGUES', None) or []
    return sorted(set(_lm_league_ids()) | {int(x) for x in market} | set(experiment.league_ids()))


def is_app_item(rec):
    """Запись из лиг, которые бот реально ставит (LM + рыночные стратегии)?"""
    if not isinstance(rec, dict):
        return True
    return _item_in_leagues(rec, set(_app_league_ids()), _lm_known_fixture_ids())


def app_filter(items):
    """Фильтр для вкладок со ставками: все лиги бота, а не только 7 лиг LM."""
    return [x for x in (items or []) if is_app_item(x)]


def _lm_snapshots_since(cutoff):
    return [r for r in storage.get_snapshots_since(cutoff) if is_lm_item(r)]


def _stats_from_history(history):
    total = len(history)
    wins = sum(1 for b in history if b.get('result') == 'win')
    losses = sum(1 for b in history if b.get('result') == 'loss')
    profit = sum(b.get('profit', 0) or 0 for b in history)
    stake_sum = sum(b.get('stake', 0) or 0 for b in history)
    return {
        'total': total, 'wins': wins, 'losses': losses,
        'total_profit': round(profit, 2),
        'winrate': round(wins / (wins + losses) * 100, 1) if (wins + losses) else 0,
        'roi': round(profit / stake_sum * 100, 1) if stake_sum else 0,
        'avg_stake': round(stake_sum / total, 2) if total else 0,
    }


_LIVE_BATCH = {'date': None, 'ts': 0.0, 'data': {}}


def _fetch_live_batch(today_str):
    """Все матчи дня одним запросом (память 15 сек на дату — Live обновляется каждые 20 сек)."""
    now = time.time()
    by_date = _LIVE_BATCH.setdefault('by_date', {})
    hit = by_date.get(today_str)
    if hit and now - hit[0] < 15:
        return hit[1]
    out = {}
    try:
        batch = football_api._make_request('/fixtures', {
            'date': today_str, 'timezone': 'Europe/Moscow'
        })
        if batch and batch.get('response'):
            for f in batch['response']:
                fid = f.get('fixture', {}).get('id')
                if fid:
                    out[fid] = f
            logger.info(f"📡 Live batch: {len(out)} матчей на {today_str}")
            from botcore import team_logos
            team_logos.safe_remember(batch['response'])
    except Exception as e:
        logger.error(f"Live batch error: {e}")
        return hit[1] if hit else {}
    for d in [d for d in by_date if d != today_str and now - by_date[d][0] > 3600]:
        del by_date[d]
    by_date[today_str] = (now, out)
    _LIVE_BATCH.update(date=today_str, ts=now, data=out)
    return out


_SIGNAL_TITLES = {
    'line_movement': '📈 <b>СИГНАЛ Line Movement</b>',
    'value': '💎 <b>СИГНАЛ Value</b> (рынок)',
    'tm25_premium': '🔥 <b>СИГНАЛ ТМ 2.5 PREMIUM</b> (рынок)',
    'tm25_standard': '⭐ <b>СИГНАЛ ТМ 2.5</b> (рынок)',
    '70_percent': '🎯 <b>СИГНАЛ Top</b> (рынок)',
    'probable': '🎲 <b>СИГНАЛ Вероятный исход</b> (p ≥ 60%, кэф выше честного)',
}


def _signal_title(md):
    title = _SIGNAL_TITLES.get(md.get('source'))
    if not title and md.get('auto_promoted'):
        from botcore import strategy_auto
        title = f"🤖 <b>СИГНАЛ {strategy_auto.source_name(md.get('source'))}</b> (включена автоматом)"
    return title or '🎯 <b>СИГНАЛ</b>'


def _persist_lm_picks(picks):
    """Сигналы (Line Movement и рыночные стратегии) -> кэш (вкладки Матчи/Live)
    + история (pending; счёт и результат проставит update_pending_bets после финала)
    + сигнал в Telegram + автоставки + учёт CLV."""
    if not picks:
        return []
    for p in picks:
        p.pop('_preloaded_odds', None)
        p.pop('_preloaded_preds', None)
        odds_age.add_min_odds(p.get('best_bet'))

    try:
        from botcore import clv_tracker
        for p in picks:
            clv_tracker.record_pick(p, source=p.get('source') or 'line_movement')
    except Exception as e:
        logger.error(f"CLV-учёт LM: {e}")

    with cache_lock:
        cache = storage.load_cache()
        # прошлые ставки на ещё не сыгранные матчи остаются: поиск не предлагает их повторно
        fids = {p.get('fixture_id') for p in picks}
        keep = [m for m in cache.get('top_matches') or []
                if m.get('fixture_id') not in fids and _is_recent(m)]
        cache['top_matches'] = picks + keep
        cache['all_analyzed'] = picks + keep
        storage.save_cache(cache)

    _save_signals(picks)
    try:
        placed = autobet_manager.place_bets_from_cache()
        if placed:
            logger.info(f"💸 Автоставок размещено: {placed}")
    except Exception as e:
        logger.error(f"Ошибка автоставок: {e}")
    return picks


def _is_recent(md, hours=4):
    """Матч ещё не начался или начался не раньше hours часов назад."""
    from botcore.clv_tracker import kickoff_from_msk
    kick = kickoff_from_msk(md.get('match_time'))
    return bool(kick) and kick > datetime.now(timezone.utc) - timedelta(hours=hours)


def _signal_known(history, md, today_str):
    """По матчу уже есть сигнал: тот же fixture_id или те же команды сегодня."""
    fid = md.get('fixture_id')
    return any((fid and h.get('fixture_id') == fid)
               or (h.get('home') == md.get('home') and h.get('away') == md.get('away')
                   and str(h.get('date', '')).split(' ')[0] == today_str) for h in history)


def has_signal(md):
    now_msk = datetime.now() + timedelta(hours=TIMEZONE_OFFSET)
    return _signal_known(storage.load_history(), md, now_msk.strftime('%Y-%m-%d'))


def publish_signal(md):
    """Один сигнал вне общего поиска (стратегия, включённая автоматом): кэш, история, Telegram, автоставка."""
    odds_age.add_min_odds(md.get('best_bet'))
    with cache_lock:
        cache = storage.load_cache()
        for k in ('top_matches', 'all_analyzed'):
            cache[k] = [m for m in cache.get(k) or [] if m.get('fixture_id') != md.get('fixture_id')] + [md]
        storage.save_cache(cache)
    _save_signals([md])
    autobet_manager.place_bet(md)


def _save_signals(picks):
    """Новые сигналы -> история (pending) + Telegram."""
    now_msk = datetime.now() + timedelta(hours=TIMEZONE_OFFSET)
    history = storage.load_history()
    today_str = now_msk.strftime('%Y-%m-%d')
    added = 0
    new_picks = []
    before = list(history)
    for md in picks:
        bb = md.get('best_bet', {}) or {}
        fid = md.get('fixture_id')
        if _signal_known(before, md, today_str):
            continue
        history.append({
            'home': md.get('home'), 'away': md.get('away'),
            'league': md.get('league'), 'league_id': md.get('league_id'),
            'country': md.get('country', ''), 'country_flag': md.get('country_flag', ''),
            'bet': bb.get('label', '—'),
            'odds': bb.get('odds', 0), 'stake': bb.get('stake', 0),
            'ev': bb.get('ev', 0), 'prob': bb.get('prob', 0),
            'result': 'pending', 'profit': 0,
            'date': now_msk.strftime('%Y-%m-%d %H:%M'),
            'match_time': md.get('match_time', ''),
            'fixture_id': fid,
            'bookmaker': bb.get('bookmaker', '—'),
            'engine': md.get('source') or 'line_movement',
            'source': md.get('source') or 'line_movement',
            'weather_reason': md.get('weather_reason', ''),
            'llm_reason': bb.get('llm_reason', ''),
            # рыночный режим: вероятность из линии Pinnacle без маржи (карточка в приложении)
            'market_anchored': bool(bb.get('market_anchored')),
            'prob_source': bb.get('prob_source', ''),
            'fair_odds': bb.get('fair_odds'),
            'min_odds': bb.get('min_odds'),      # «брать от»: ниже перевеса уже нет
            'model_prob': bb.get('model_prob'),
            'steam_move': (md.get('source') or 'line_movement') == 'line_movement',
            'clv_adjusted': True, 'score': 0,
            'probable': md.get('probable'),
            # Line Movement: движение кэфа на момент ставки (окно матча в приложении)
            'movement_pct': bb.get('movement_pct'),
            'movement_hours': bb.get('movement_hours'),
            'old_odds': bb.get('old_odds'),
            'snapshots_count': bb.get('snapshots_count'),
            'direction': bb.get('direction'),
        })
        added += 1
        new_picks.append(md)
    if added:
        storage.save_history(history)
        logger.info(f"📝 Сигналы: добавлено в историю {added}")
    # Telegram-сигнал для ручной ставки (только новые, без повторов)
    if getattr(Config, 'LM_TELEGRAM_SIGNALS', True):
        import html as _html
        for md in new_picks:
            try:
                bb = md.get('best_bet', {}) or {}
                txt = (f"{_signal_title(md)}\n\n"
                       f"🏟️ {_html.escape(str(md.get('home', '')))} vs {_html.escape(str(md.get('away', '')))}\n"
                       f"🏆 {_html.escape(str(md.get('league', '')))}\n"
                       f"🎯 {_html.escape(str(bb.get('label', '—')))} @ {bb.get('odds', '—')}\n"
                       + (f"✋ <b>Брать от {bb['min_odds']:.2f}</b>, ниже перевеса нет\n" if bb.get('min_odds') else '') +
                       f"📈 EV: {bb.get('ev', 0)}% | Prob: {bb.get('prob', 0)}%\n"
                       f"🏦 {_html.escape(str(bb.get('bookmaker', '—')))}\n"
                       f"🕒 Начало: {md.get('match_time', '—')} (МСК)")
                from botcore import value_filter
                strength = value_filter.signal_line(md)
                if strength:
                    txt += f"\n{strength}"
                if md.get('probable'):
                    from botcore.probable import format_outcome_lines
                    txt += "\n\n🎲 <b>Вероятные исходы</b>\n" + format_outcome_lines(md['probable'])
                send_telegram(txt)
            except Exception as e:
                logger.error(f"LM telegram signal: {e}")


def _lm_league_ids():
    """ID лиг Line Movement из конфига (единый источник правды)."""
    return [int(x) for x in (getattr(Config, 'LINE_MOVEMENT_LEAGUE_IDS', None) or [])]


def _lm_dates():
    now_msk = datetime.now() + timedelta(hours=TIMEZONE_OFFSET)
    days = int(getattr(Config, 'LINE_MOVEMENT_SNAPSHOT_DAYS_AHEAD', 1))
    return [(now_msk + timedelta(days=i)).strftime('%Y-%m-%d') for i in range(days + 1)]


def _lm_fixtures_for(league_id, date):
    """Ещё не начавшиеся матчи лиги на дату (сырой формат API-Football)."""
    try:
        fixtures = football_api.get_matches(league_id, date) or []
    except Exception as e:
        logger.error(f"[LM-SNAP] fixtures {league_id} {date}: {e}")
        return []
    out = []
    now_ts = time.time()
    for f in fixtures:
        fx = f.get('fixture') or {}
        if not fx.get('id'):
            continue
        if (f.get('league') or {}).get('id') != league_id:
            continue
        if (fx.get('status') or {}).get('short') not in ('NS', 'TBD'):
            continue
        ts = fx.get('timestamp')
        if ts and ts <= now_ts:      # кэш матчей живёт 12 ч — статус мог устареть
            continue
        out.append(f)
    return out


def lm_collect_fixtures():
    """Матчи ТОЛЬКО из LINE_MOVEMENT_LEAGUE_IDS на сегодня/завтра (МСК), ещё не начавшиеся."""
    out = {}
    for lid in _lm_league_ids():
        for date in _lm_dates():
            for f in _lm_fixtures_for(lid, date):
                out[f['fixture']['id']] = f
    return list(out.values())


def lm_take_snapshots():
    """Снимки кэфов ТОЛЬКО по лигам Line Movement. Не зависит от кэша стратегий."""
    ids = _lm_league_ids()
    if not ids:
        logger.warning("[LM-SNAP] LINE_MOVEMENT_LEAGUE_IDS пуст — снимки не делаются")
        return 0
    bet_types = getattr(Config, 'LINE_MOVEMENT_BET_TYPES', ['2'])
    saved_total = 0
    for lid in ids:
        lname = Config.LEAGUE_NAMES.get(lid, str(lid))
        for date in _lm_dates():
            fixtures = _lm_fixtures_for(lid, date)
            if not fixtures:
                continue
            try:
                odds_map = football_api.get_odds_fresh_for_league(lid, date)
            except Exception as e:
                logger.error(f"[LM-SNAP] odds {lid} {date}: {e}")
                continue
            with_odds = saved = 0
            for f in fixtures:
                fid = f['fixture']['id']
                fo = odds_map.get(fid)
                if not fo:
                    continue
                with_odds += 1
                teams = f.get('teams') or {}
                home = (teams.get('home') or {}).get('name', '')
                away = (teams.get('away') or {}).get('name', '')
                league = (f.get('league') or {}).get('name', lname)
                try:
                    mt_msk = parse_match_time_to_msk((f.get('fixture') or {}).get('date', ''))
                except Exception:
                    mt_msk = ''
                for sel, key in (('1', 'home_odds'), ('X', 'draw_odds'), ('2', 'away_odds')):
                    if fo.get(key, 0) > 1.01:
                        if storage.save_odds_snapshot(fid, '1X2', sel, fo[key], 'LM-Job', home, away, league,
                                                      league_id=lid, match_time=mt_msk):
                            saved += 1
                for sel, key in (('1X', '1x_odds'), ('X2', 'x2_odds')):
                    if (sel in bet_types or sel in ('1X', 'X2')) and fo.get(key, 0) > 1.01:
                        if storage.save_odds_snapshot(fid, 'DC', sel, fo[key], 'LM-Job', home, away, league,
                                                      league_id=lid, match_time=mt_msk):
                            saved += 1
            saved_total += saved
            logger.info(f"📸 [LM-SNAP] {lname} {date}: матчей {len(fixtures)}, "
                        f"с кэфами {with_odds}, новых снимков {saved}")
    logger.info(f"📸 [LM-SNAP] Итого новых снимков: {saved_total}")
    return saved_total


_snapshot_lock = Lock()


def snapshot_odds_for_upcoming(custom_matches=None):
    """Совместимая обёртка (планировщик, /snapshot, /api/snapshot, поиск).
    custom_matches игнорируется: берём матчи только из LINE_MOVEMENT_LEAGUE_IDS."""
    if not _snapshot_lock.acquire(blocking=False):
        logger.warning("⏭️ snapshot уже выполняется — пропуск")
        return 0
    try:
        return lm_take_snapshots()
    finally:
        _snapshot_lock.release()


_BM_ODDS_FILE = os.path.join(DATA_DIR, 'bookmaker_odds.json')
_bm_lock = Lock()


def _bm_odds_load():
    try:
        with open(_BM_ODDS_FILE, 'r', encoding='utf-8') as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _store_bookmaker_odds(fid, fo):
    """Кэфы по каждому букмекеру: первый увиденный набор и последний (для сравнения букмекеров)."""
    try:
        bms = fo.get('all_bookmakers') or {}
        if not bms or not fid:
            return
        now = datetime.now()
        stamp = now.strftime('%Y-%m-%d %H:%M:%S')
        with _bm_lock:
            d = _bm_odds_load()
            rec = d.get(str(fid)) or {'first': bms}
            rec['last'] = bms
            rec['ts'] = stamp
            d[str(fid)] = rec
            lim = (now - timedelta(days=4)).strftime('%Y-%m-%d %H:%M:%S')
            d = {k: v for k, v in d.items() if v.get('ts', '') >= lim}
            tmp = _BM_ODDS_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, _BM_ODDS_FILE)
    except Exception as e:
        logger.warning(f"_store_bookmaker_odds: {e}")


def _save_snapshot_from_odds(fo, fid, home='', away='', league=''):
    try:
        if not fo:
            return 0
        _store_bookmaker_odds(fid, fo)
        bookmaker = fo.get('bookmaker', 'Football API')
        saved = 0

        has_1x2 = (fo.get('home_odds', 0) > 1.01 or
                   fo.get('away_odds', 0) > 1.01 or
                   fo.get('draw_odds', 0) > 1.01)
        if has_1x2:
            odds_map = {
                '1': fo.get('home_odds', 0),
                'X': fo.get('draw_odds', 0),
                '2': fo.get('away_odds', 0),
            }
            for sel, odd in odds_map.items():
                if odd and odd > 1.01:
                    if storage.save_odds_snapshot(
                        fixture_id=fid, market='1X2',
                        selection=sel, odds=odd, bookmaker=bookmaker,
                        home=home, away=away, league=league
                    ):
                        saved += 1

        x2_odd = fo.get('x2_odds', 0) or 0
        x1_odd = fo.get('1x_odds', 0) or 0
        if x2_odd > 1.01:
            if storage.save_odds_snapshot(
                fixture_id=fid, market='DC',
                selection='X2', odds=x2_odd, bookmaker=bookmaker,
                home=home, away=away, league=league
            ):
                saved += 1
        if x1_odd > 1.01:
            if storage.save_odds_snapshot(
                fixture_id=fid, market='DC',
                selection='1X', odds=x1_odd, bookmaker=bookmaker,
                home=home, away=away, league=league
            ):
                saved += 1

        btts_yes = fo.get('btts_yes', 0) or 0
        if btts_yes > 1.01:
            if storage.save_odds_snapshot(
                fixture_id=fid, market='BTTS',
                selection='BTTS', odds=btts_yes, bookmaker=bookmaker,
                home=home, away=away, league=league
            ):
                saved += 1

        return saved
    except Exception as e:
        logger.error(f"_save_snapshot_from_odds: {e}")
        return 0
