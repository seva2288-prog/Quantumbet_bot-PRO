# -*- coding: utf-8 -*-
"""
Возраст кэфов и минимальный кэф «брать от».

API-Football обновляет предматчевую линию не постоянно, а примерно раз в 4 часа (обычно
в начале 11, 15, 19 и 21 ч МСК) и отдаёт время обновления в поле `update`. Проверка 30 ставок
16–20.12.2026: почти половина была записана по кэфу, которого в конторе уже не было.
Поэтому ставку выбираем только по линии не старше ODDS_MAX_AGE_MIN минут.

Время обновления лежит в odds_data['updated_at'] (UTC, 'YYYY-MM-DD HH:MM:SS').
Если его нет (другой источник, старый кэш) — считаем линию свежей.
"""
import math
from datetime import datetime, timezone

# API-Football хранит ответ /odds на каждый набор параметров около 3 часов: по обычному запросу
# (его каждые 20 минут шлёт line_watch) линия, обновлённая в 15:05 МСК, может быть видна только
# в 17:00. 26.12.2026 поиск в 15:40 так получил по АПЛ кэфы 11:05, хотя в API уже были 15:05.
# Поэтому поиск спрашивает линию отдельным запросом: пояса без сдвига от UTC дают те же матчи
# и даты, но свой сохранённый ответ. Второй пояс нужен, если и первый ответ оказался старым.
SEARCH_TIMEZONES = ('Atlantic/Reykjavik', 'Africa/Abidjan')

# Линию одного матча (закрытие CLV, проверка кэфа) спрашивают каждые 10 минут, и один и тот же
# запрос застревал на старом ответе: 26.12.2026 в 19:50 МСК он отдавал 15:05 вместо 19:02.
# Поэтому пояс меняется каждые 30 минут; круг из 8 поясов (4 часа) длиннее жизни ответа (3 часа).
FIXTURE_TIMEZONES = ('Africa/Accra', 'Africa/Dakar', 'Africa/Bamako', 'Africa/Banjul',
                     'Africa/Conakry', 'Africa/Freetown', 'Africa/Lome', 'Africa/Monrovia')
FIXTURE_TZ_SLOT_MIN = 30

FMT = '%Y-%m-%d %H:%M:%S'

# итог последнего поиска рыночных стратегий: сколько матчей пропущено из-за старой линии
last_skipped = {'stale': 0}


def skipped_note():
    """Строка для отчёта о поиске, если матчи пропущены из-за старых кэфов."""
    n = last_skipped['stale']
    if not n:
        return ''
    from app.config import Config
    return (f"\n🕒 Кэфы ещё не обновились, пропущено матчей: {n}."
            f" Свежие обычно бывают к {', '.join(Config.AUTO_SEARCH_TIMES_MSK)} МСК")


def parse_update(value):
    """'2026-12-20T18:00:22+00:00' -> '2026-12-20 18:00:22' (UTC) или None."""
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime(FMT)


def response_update(items):
    """Время обновления линии из ответа /odds (самое позднее среди элементов)."""
    return max((u for u in (parse_update((i or {}).get('update')) for i in items or []) if u), default=None)


def updated_at(odds_data):
    """-> datetime (UTC, без tzinfo) или None."""
    try:
        return datetime.strptime((odds_data or {}).get('updated_at') or '', FMT)
    except ValueError:
        return None


def _utc(now=None):
    now = now or datetime.now(timezone.utc)
    return now.astimezone(timezone.utc).replace(tzinfo=None) if now.tzinfo else now


def fixture_timezone(now=None):
    """Пояс для запроса линии одного матча в текущие полчаса."""
    minutes = int((_utc(now) - datetime(1970, 1, 1)).total_seconds() // 60)
    return FIXTURE_TIMEZONES[minutes // FIXTURE_TZ_SLOT_MIN % len(FIXTURE_TIMEZONES)]


def is_stale(odds_data, now=None, max_age_min=None):
    upd = updated_at(odds_data)
    if upd is None:
        return False
    if max_age_min is None:
        from app.config import Config
        max_age_min = getattr(Config, 'ODDS_MAX_AGE_MIN', 75)
    return max_age_min > 0 and (_utc(now) - upd).total_seconds() > max_age_min * 60


def newest(a, b):
    """Две линии лиги {fixture_id: odds} -> по каждому матчу более поздняя."""
    out = dict(a or {})
    for fid, o in (b or {}).items():
        if fid not in out or (o.get('updated_at') or '') > (out[fid].get('updated_at') or ''):
            out[fid] = o
    return out


def min_odds(fair_odds, min_edge_pct=None):
    """Минимальный кэф, при котором у ставки ещё есть нужный перевес над честной ценой."""
    try:
        fair = float(fair_odds or 0)
    except (TypeError, ValueError):
        return None
    if fair <= 1.0:
        return None
    if min_edge_pct is None:
        from app.config import Config
        min_edge_pct = getattr(Config, 'MARKET_MIN_EDGE', 2.0)
    return math.ceil(round(fair * (1 + float(min_edge_pct) / 100) * 100, 6)) / 100


def add_min_odds(best_bet):
    """Дописывает min_odds рыночной ставке (вероятность — из линии, а не из модели)."""
    if best_bet and best_bet.get('market_anchored') and not best_bet.get('min_odds'):
        m = min_odds(best_bet.get('fair_odds'))
        if m:
            best_bet['min_odds'] = m
    return best_bet
