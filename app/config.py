"""Конфигурация бота — Quantum Bet Bot PRO
Обновлено под тариф Ultra (75 000 req/day, 450 req/min)
★ ВЕРСИЯ 3.13 — Line Movement v5.1 (RLM EPL + MIN_SPAN_HOURS)
"""
import os
import sys
import sqlite3
import requests
from dotenv import load_dotenv
from datetime import datetime

load_dotenv()


class Config:
    # ============================================================
    # === ТЕЛЕГРАМ ===
    # ============================================================
    TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
    ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "")
    CHANNEL_ID = os.getenv("CHANNEL_ID", "")

    # ============================================================
    # === FOOTBALL API (Ultra 75k) ===
    # ============================================================
    FOOTBALL_API_KEY = os.getenv("FOOTBALL_API_KEY", "").strip()
    FOOTBALL_API_URL = os.getenv("FOOTBALL_API_URL", "https://v3.football.api-sports.io").rstrip("/")
    
    FOOTBALL_API_MAX_RPM = 400 

    # ============================================================
    # === WEATHER API ===
    # ============================================================
    WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "")
    WEATHER_API_URL = os.getenv("WEATHER_API_URL", "https://api.openweathermap.org/data/2.5")
    WEATHER_ENABLED = bool(WEATHER_API_KEY)

    WEATHER_SKIP_RAIN_MM = 4.0
    WEATHER_SKIP_WIND_MS = 15.0
    WEATHER_SKIP_SNOW = True
    WEATHER_SKIP_TEMP_MIN = -10
    WEATHER_SKIP_TEMP_MAX = 40

    WEATHER_RAIN_XG_PENALTY = 0.90
    WEATHER_HEAVY_RAIN_XG_PENALTY = 0.80
    WEATHER_WIND_XG_PENALTY = 0.92
    WEATHER_HEAT_XG_PENALTY = 0.95
    WEATHER_COLD_XG_PENALTY = 0.93

    # ============================================================
    # === ODDS API (ОТКЛЮЧЕНО) ===
    # ============================================================
    ODDS_API_KEY = ""
    ODDS_API_URL = "https://api.the-odds-api.com/v4"
    BACKUP_ODDS_KEYS = []
    ODDS_API_DAILY_LIMIT = 0  

    # ============================================================
    # === LLM ===
    # ============================================================
    LLM_PROVIDER = os.getenv("LLM_PROVIDER", "deepseek")
    LLM_API_KEY = os.getenv("LLM_API_KEY", "")
    DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", LLM_API_KEY or "")
    LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
    LLM_ENABLED = bool(DEEPSEEK_API_KEY or LLM_API_KEY)

    # ============================================================
    # === ИНФРАСТРУКТУРА ===
    # ============================================================
    DATABASE_URL = os.getenv("DATABASE_URL", "/data/bot.db")
    REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "15"))
    # ★ Европейский сезон стартует в июле: с января по июнь это ещё прошлый год
    USE_SEASON = int(os.getenv("USE_SEASON", str(datetime.now().year if datetime.now().month >= 7 else datetime.now().year - 1)))
    CACHE_TTL = int(os.getenv("CACHE_TTL", "600"))

    USE_API_LEAGUES = False  

    # ============================================================
    # === PREDICTION ENGINE ===
    # ============================================================
    PREDICTION_ENGINE = os.getenv("PREDICTION_ENGINE", "heuristic")

    # Вероятность исхода — из рынка (Pinnacle без маржи или консенсус букмекеров),
    # ставка — только при перевесе лучшего коэффициента над справедливым.
    # Обоснование и цифры: tools/backtest/README.md. false = старый расчёт.
    MARKET_ANCHOR_ENABLED = os.getenv("MARKET_ANCHOR_ENABLED", "true").lower() in ("1", "true", "yes")
    # Рыночные стратегии (value, ТМ 2.5, top) в /update рядом с Line Movement
    MARKET_STRATEGIES_ENABLED = os.getenv("MARKET_STRATEGIES_ENABLED", "true").lower() in ("1", "true", "yes")
    # Лайв-сигнал 85': уведомление в личку админа, когда фаворит ≥65% не ведёт к 85-й минуте.
    # Порог: лайв-кэф на ТБ (счёт + 0.5) выше честного по бэктесту (2.0–2.4).
    LATE85_ALERTS_ENABLED = os.getenv("LATE85_ALERTS_ENABLED", "true").lower() in ("1", "true", "yes")
    # «Вероятные исходы» в лайве (botcore/live_probable.py): оценка каждые N минут + бумажный журнал
    LIVE_PROBABLE_ENABLED = os.getenv("LIVE_PROBABLE_ENABLED", "true").lower() in ("1", "true", "yes")
    LIVE_PROBABLE_PAPER_ENABLED = os.getenv("LIVE_PROBABLE_PAPER_ENABLED", "true").lower() in ("1", "true", "yes")
    LIVE_PROBABLE_MINUTES = int(os.getenv("LIVE_PROBABLE_MINUTES", "3"))
    LIVE_PROBABLE_MIN_PROB = float(os.getenv("LIVE_PROBABLE_MIN_PROB", "60"))
    LIVE_PROBABLE_MIN_EDGE = float(os.getenv("LIVE_PROBABLE_MIN_EDGE", "3"))
    LIVE_PROBABLE_MAX_EDGE = float(os.getenv("LIVE_PROBABLE_MAX_EDGE", "15"))
    LIVE_PROBABLE_MAX_GAP = float(os.getenv("LIVE_PROBABLE_MAX_GAP", "12"))
    LIVE_PROBABLE_LAST_MINUTE = int(os.getenv("LIVE_PROBABLE_LAST_MINUTE", "85"))
    # Отдельный счёт сигналов на 71–85' (одна ставка на матч, до 150 матчей без денег)
    LIVE71_PAPER_ENABLED = os.getenv("LIVE71_PAPER_ENABLED", "true").lower() in ("1", "true", "yes")
    # Бумага «Камбэк фаворита»: хозяин-фаворит (≥ HT2_FAV_MIN% до матча) проигрывает 2 мяча в перерыве -> П1
    HT2_PAPER_ENABLED = os.getenv("HT2_PAPER_ENABLED", "true").lower() in ("1", "true", "yes")
    HT2_FAV_MIN = float(os.getenv("HT2_FAV_MIN", "55"))
    LATE85_ODDS_MIN = float(os.getenv("LATE85_ODDS_MIN", "2.4"))
    # Бумажные ставки ТБ/ТМ (голов + 0.5) после отмены гола в 1-м тайме, все лайв-матчи (botcore/var_bets.py).
    # VAR_PUSH_ENABLED: сообщение админу в Telegram о каждой отмене гола (оба тайма).
    VAR_BETS_ENABLED = os.getenv("VAR_BETS_ENABLED", "true").lower() in ("1", "true", "yes")
    VAR_PUSH_ENABLED = os.getenv("VAR_PUSH_ENABLED", "true").lower() in ("1", "true", "yes")
    # Сообщение админу о красной карточке в 1-м тайме, все лайв-матчи
    # «Лишний гол на табло»: гол А отменён по VAR, потом забила Б -> «проверь табло Фонбета» (botcore/phantom_score.py)
    PHANTOM_PUSH_ENABLED = os.getenv("PHANTOM_PUSH_ENABLED", "true").lower() in ("1", "true", "yes")
    RED_PUSH_ENABLED = os.getenv("RED_PUSH_ENABLED", "true").lower() in ("1", "true", "yes")
    VAR_CHECK_SECONDS = int(os.getenv("VAR_CHECK_SECONDS", os.getenv("VAR_ALERT_SECONDS", "30")))
    MARKET_MAX_PICKS = int(os.getenv("MARKET_MAX_PICKS", "10"))
    MARKET_MIN_EDGE = float(os.getenv("MARKET_MIN_EDGE", "2"))    # %, минимальный перевес
    MARKET_MAX_EDGE = float(os.getenv("MARKET_MAX_EDGE", "15"))   # %, выше — вероятно ошибка в линии
    # «Вероятные исходы» (botcore/probable.py): по матчу самые вероятные исходы по линии Pinnacle;
    # «ставка» — только при вероятности ≥ PROBABLE_MIN_PROB и кэфе выше честного на MARKET_MIN_EDGE+.
    # Бэктест 35 тыс. матчей: p≥60% и перевес ≥2% — ROI +5.4%, CLV +2.3%; без фильтра цены −4%.
    PROBABLE_BETS_ENABLED = os.getenv("PROBABLE_BETS_ENABLED", "true").lower() in ("1", "true", "yes")
    PROBABLE_MIN_PROB = float(os.getenv("PROBABLE_MIN_PROB", "60"))   # %
    PROBABLE_MAX_PICKS = int(os.getenv("PROBABLE_MAX_PICKS", "10"))
    PROBABLE_TOP_N = int(os.getenv("PROBABLE_TOP_N", "5"))
    # Бумажные стратегии (botcore/paper.py): ничьи Эредивизи и гранды Португалии дома
    # только пишутся в CLV-трекер (без сигналов и автоставок), отдельной строкой в отчёте.
    PAPER_STRATEGIES_ENABLED = os.getenv("PAPER_STRATEGIES_ENABLED", "true").lower() in ("1", "true", "yes")
    # Бумага «азиатские линии» (botcore/asian.py): правило рыночных стратегий на всех линиях форы
    # и на азиатских тоталах; источники paper_asian_ah / paper_asian_tot, CLV к закрытию Pinnacle.
    ASIAN_PAPER_ENABLED = os.getenv("ASIAN_PAPER_ENABLED", "true").lower() in ("1", "true", "yes")
    ASIAN_MIN_EDGE = float(os.getenv("ASIAN_MIN_EDGE", "2"))     # %
    ASIAN_LINE_RANGE = float(os.getenv("ASIAN_LINE_RANGE", "0.25"))  # основная линия Pinnacle ± столько
    # Бумажная стратегия «Составы» (botcore/lineups.py): за ~час до матча сравнивает старт с основой
    # команды; при разнице ротации >= LINEUP_DELTA_MIN пишет ставку и её инверсию в CLV-трекер.
    LINEUP_PAPER_ENABLED = os.getenv("LINEUP_PAPER_ENABLED", "true").lower() in ("1", "true", "yes")
    LINEUP_DELTA_MIN = int(os.getenv("LINEUP_DELTA_MIN", "3"))
    # Бумажная стратегия «Карточки» (botcore/cards_paper.py): ТБ/ТМ карточек (жёлтые + красные),
    # линия Pinnacle, CLV к закрытию. Только журнал data/cards_paper.json, без ставок.
    CARDS_PAPER_ENABLED = os.getenv("CARDS_PAPER_ENABLED", "true").lower() in ("1", "true", "yes")
    CARDS_MIN_EDGE = float(os.getenv("CARDS_MIN_EDGE", "3"))     # %, модель × лучший кэф − 1
    CARDS_LEAGUE_IDS = [int(x) for x in os.getenv("CARDS_LEAGUE_IDS", "39,40,61,78,135,140,141").split(",")
                        if x.strip()]
    # Движение линии Pinnacle по матчам лиг приложения + пуш админу при падении кэфа на LINE_DROP_ALERT_PCT%.
    LINE_WATCH_ENABLED = os.getenv("LINE_WATCH_ENABLED", "true").lower() in ("1", "true", "yes")
    LINE_ALERTS_ENABLED = os.getenv("LINE_ALERTS_ENABLED", "true").lower() in ("1", "true", "yes")
    LINE_WATCH_MINUTES = int(os.getenv("LINE_WATCH_MINUTES", "20"))
    LINE_DROP_ALERT_PCT = float(os.getenv("LINE_DROP_ALERT_PCT", "10"))
    # пуш о падении — только если у какой-то конторы кэф выше честной цены Pinnacle на столько %
    LINE_ALERT_MIN_EDGE = float(os.getenv("LINE_ALERT_MIN_EDGE", "2"))
    # Поздний скан (бумага paper_late_value): на тех же снимках линии за LATE_SCAN_HOURS ч до начала
    # ищем исход, где кэф конторы выше честной цены Pinnacle на LATE_SCAN_MIN_EDGE..MARKET_MAX_EDGE %.
    # Ближе к началу Pinnacle уже сдвинулся, мягкие конторы ещё нет. Без новых запросов к API.
    LATE_SCAN_ENABLED = os.getenv("LATE_SCAN_ENABLED", "true").lower() in ("1", "true", "yes")
    LATE_SCAN_HOURS = float(os.getenv("LATE_SCAN_HOURS", "3"))
    LATE_SCAN_MIN_EDGE = float(os.getenv("LATE_SCAN_MIN_EDGE", "2"))
    # Бумага «Фаворит и ТБ растут вместе» (botcore/fav_over.py): ТБ 2.5 перед матчем, если у Pinnacle
    # выросли и тотал (сдвиг logit), и преимущество фаворита (голы). Пороги — из бэктеста 19/20–21/22.
    FAV_OVER_ENABLED = os.getenv("FAV_OVER_ENABLED", "true").lower() in ("1", "true", "yes")
    FAV_OVER_MIN_TOTAL = float(os.getenv("FAV_OVER_MIN_TOTAL", "0.095"))
    FAV_OVER_MIN_SUP = float(os.getenv("FAV_OVER_MIN_SUP", "0.125"))
    # Пометка ставок на победу, фору и тотал 2.5 «сильная» / «слабая» (botcore/value_filter.py)
    VALUE_FILTER_ENABLED = os.getenv("VALUE_FILTER_ENABLED", "true").lower() in ("1", "true", "yes")
    # Слабые победы не ставим, а пишем на бумагу (paper_weak_win): видно, помогает ли пропуск
    WEAK_WIN_SKIP_ENABLED = os.getenv("WEAK_WIN_SKIP_ENABLED", "true").lower() in ("1", "true", "yes")
    # Бумага «Сильные победы» (paper_strong_win): все признаки за, кэф выше честного хотя бы на столько %
    STRONG_WIN_ENABLED = os.getenv("STRONG_WIN_ENABLED", "true").lower() in ("1", "true", "yes")
    STRONG_WIN_MIN_EDGE = float(os.getenv("STRONG_WIN_MIN_EDGE", "0"))
    # То же на основной линии азиатской форы (paper_strong_ah), порог кэфа общий
    STRONG_AH_ENABLED = os.getenv("STRONG_AH_ENABLED", "true").lower() in ("1", "true", "yes")
    # Автопоиск (то же, что /update) по расписанию в эти часы МСК. Раньше был интервал «раз в 6 ч
    # от старта процесса»: каждый деплой сбрасывал таймер, и поиск переставал запускаться.
    AUTO_SEARCH_ENABLED = os.getenv("AUTO_SEARCH_ENABLED", "true").lower() in ("1", "true", "yes")
    # На сколько дней вперёд искать матчи: сегодня + N дней (botcore/week_matches.py).
    SEARCH_DAYS_AHEAD = int(os.getenv("SEARCH_DAYS_AHEAD", "7"))
    # Время — сразу после обновления кэфов в API-Football (примерно 11:00–11:35, 15:00–15:35,
    # 19:00–19:35 и 21:00 МСК): в остальные часы линия уже старая и ставки по ней не ищем.
    # 06:05 — для матчей через 2–7 дней: их кэфы обновляются раз в сутки, обычно в 03:30–06:00 МСК.
    AUTO_SEARCH_TIMES_MSK = [t.strip() for t in os.getenv("AUTO_SEARCH_TIMES_MSK", "06:05,11:40,15:40,19:40,21:10").split(",")
                             if t.strip()]
    # Кэфы старше стольких минут в рыночные ставки не берём (botcore/odds_age.py). 0 — не проверять.
    ODDS_MAX_AGE_MIN = float(os.getenv("ODDS_MAX_AGE_MIN", "75"))
    MIN_ODDS = 1.40
    MAX_ODDS = 8.00

    # ============================================================
    # === СТАВКИ ===
    # ============================================================
    MAX_BETS_PER_RUN = 30

    # ============================================================
    # === 70%+ ===
    # ============================================================
    XG_MIN_70 = 1.2
    XG_MAX_70 = 3.8
    EV_MIN_70 = 10
    PROB_MIN_70 = 50
    PROB_MAX_70 = 85.0
    POSITION_MAX_70 = 18
    SKIP_MID_TABLE_70 = False
    LIMIT_BET_TYPE_70 = 15
    LIMIT_LEAGUE_70 = 5
    MIN_ODD_70 = 1.40
    MAX_ODD_70 = 8.00

    # ============================================================
    # === КАЛИБРОВКА ===
    # ============================================================
    CALIBRATION_FACTOR = 0.91
    CALIBRATION_BY_BUCKET = {
        (0, 50):   1.00,
        (50, 65):  1.00,
        (65, 70):  1.00,
        (70, 75):  0.77,
        (75, 80):  0.90,
        (80, 85):  0.78,
        (85, 90):  0.65,
        (90, 100): 0.60,
    }

    # ============================================================
    # === ФИНАЛЬНЫЙ ФИЛЬТР ===
    # ============================================================
    EV_FINAL_MIN = -15
    EV_FINAL_MAX = 150
    PROB_FINAL_MIN = 42

    # ============================================================
    # === X2 ===
    # ============================================================
    X2_ENABLED = False
    X2_MIN_POSITION_DIFF = 3
    X2_MAX_POSITION = 20
    X2_MIN_EV = 10
    X2_MIN_PROB = 52
    X2_BOTH_SIDES = False
    X2_MAX_PCT_OF_BETS = 0.40
    X2_HOME_BONUS = 3.0
    X2_AWAY_PENALTY = 2.0

    MIN_ODDS_1X = 1.70

    # ============================================================
    # ★ BTTS (Обе Забьют)
    # ============================================================
    BTTS_ENABLED = False
    BTTS_MAX_BETS = 3
    BTTS_MIN_ODDS = 1.60
    BTTS_MAX_ODDS = 2.20
    BTTS_MIN_EV = 8
    BTTS_MIN_PROB = 50
    BTTS_MIN_XG_EACH = 0.9
    BTTS_MIN_TOTAL_XG = 2.0

    BTTS_LEAGUE_WHITELIST = [
        'Bundesliga', '2. Bundesliga', '3. Liga',
        'Eredivisie', 'Eerste Divisie',
        'Championship', 'League One',
        'Süper Lig', 'Super League',
        'Eliteserien', 'OBOS-ligaen',
        'Superliga', '1. Division',
        'Brasileirão', 'Argentina Primera',
        'MLS', 'J1 League', 'Chinese Super League',
        'South Africa Premier', 'A-League',
    ]
    BTTS_LEAGUE_BONUS = 5

    BTTS_LEAGUE_BLACKLIST = [
        'Serie A', 'Serie B', 'Ligue 2', 'La Liga 2',
        'Ekstraklasa', 'I Liga', 'HNL', '2. HNL',
        'РПЛ', 'Первая Лига', 'Вторая Лига Б',
        'Persha Liga', 'Premier League Ukraine',
    ]

    BTTS_FORM_FILTER = True
    BTTS_FORM_MIN_SCORING = 3
    BTTS_H2H_FILTER = False
    BTTS_H2H_MIN_MATCHES = 4
    BTTS_H2H_MIN_PCT = 60
    BTTS_MAX_LEAGUE_BETS = 1
    BTTS_INCLUDE_INTERNATIONAL = False

    # ============================================================
    # ★ СТАТИСТИКА: УГЛОВЫЕ И КАРТОЧКИ
    # ============================================================
    STATS_ENABLED = False
    STATS_MIN_EV = 12           
    STATS_MIN_PROB = 55         
    STATS_CORNERS_MIN_AVG = 8.5 
    STATS_CARDS_MIN_AVG = 3.5   
    
    # ============================================================
    # ★ LINE MOVEMENT (Аномалии кэфов) — v5.1
    # ============================================================
    LINE_MOVEMENT_ENABLED = True

    LINE_MOVEMENT_MIN_DROP_PCT = -4.0
    LINE_MOVEMENT_MAX_DROP_PCT = -15.0
    LINE_MOVEMENT_MIN_RISE_PCT = 8.0
    LINE_MOVEMENT_MAX_RISE_PCT = 20.0

    LINE_MOVEMENT_HOURS_BEFORE = 12
    LINE_MOVEMENT_MIN_SNAPSHOTS = 3
    LINE_MOVEMENT_MAX_SNAPSHOTS = 20

    # ★ v5.1: мин. разброс снимков во времени (часы)
    LINE_MOVEMENT_MIN_SPAN_HOURS = 0.5

    LINE_MOVEMENT_TRADE_DROPS = True
    LINE_MOVEMENT_TRADE_RISES = False

    LINE_MOVEMENT_BET_TYPES = ['2']
    LM_TELEGRAM_SIGNALS = True          # Telegram-сигнал на каждую новую ставку Line Movement

    LINE_MOVEMENT_MAX_BETS = 3
    LINE_MOVEMENT_MAX_LEAGUE_BETS = 1

    LINE_MOVEMENT_MIN_ODDS = 2.0
    LINE_MOVEMENT_MAX_ODDS = 4.5

    LINE_MOVEMENT_STAKE_PCT = 0.015

    # ★ v5.1: RLM-фильтр для Premier League
    RLM_EPL_MIN_HOURS = 1.0
    RLM_EPL_MIN_CHANGE_PCT = 6.0
    RLM_EPL_REQUIRE_RISE = False

    LINE_MOVEMENT_LEAGUE_BLACKLIST = [
        'Primera Federación', 'Serie C', '3. Liga', 'National',
        'Eerste Divisie', 'Challenger Pro League',
        'TFF 1. Lig', 'Persha Liga', 'I Liga', '2. HNL',
        'OBOS-ligaen', '2. Liga', 'Вторая Лига Б',
    ]

    # ============================================================
    # ★ LINE MOVEMENT — Whitelist лиг
    # ============================================================
    # ★ ЕДИНЫЙ ИСТОЧНИК ПРАВДЫ: ID лиг (API-Football) для Line Movement.
    #   Снимки кэфов, поиск матчей и сам LM работают ТОЛЬКО по этим лигам.
    #   Чтобы добавить/убрать лигу — правь только этот список.
    #   39=АПЛ, 197=Греция Super League, 88=Эредивизи, 94=Примейра,
    #   144=Бельгия Pro League, 180=Шотландия Championship, 179=Шотландия Premiership
    LINE_MOVEMENT_LEAGUE_IDS = [39, 197, 88, 94, 144, 180, 179]

    # ★ Лиги для рыночных стратегий (value, ТМ 2.5, top): ставка от линии Pinnacle без маржи,
    #   поэтому берём лиги с ликвидной линией. Отбор — бэктест рыночного режима на
    #   football-data.co.uk, сезоны 22/23–24/25: средний CLV против закрытия Pinnacle ≥ +2%.
    #   Греция (CLV −0.2%), Португалия (+0.2%), Шотландия Premiership (+0.9%) не прошли —
    #   в них остаётся только Line Movement. Еврокубки в архиве нет, добавлены за ликвидность линии.
    #   Пустой список = рыночные стратегии по всем лигам из LEAGUES.
    MARKET_LEAGUE_IDS = [
        39, 40,          # Англия: АПЛ, Championship
        140, 141,        # Испания: Ла Лига, Ла Лига 2
        78, 79,          # Германия: Бундеслига, 2. Бундеслига
        135, 136,        # Италия: Серия А, Серия B
        61, 62,          # Франция: Лига 1, Лига 2
        88, 144, 203,    # Нидерланды, Бельгия, Турция
        2, 3, 848,       # Лига чемпионов, Лига Европы, Лига конференций
    ]

    # ★ Экспериментальные лиги: матчи, проверка кэфа и лайв в приложении есть, но ставки идут
    #   отдельным бумажным счётом (стратегии exp_dz2 и exp_dz2_live в botcore/strategy_auto.py)
    #   и не смешиваются с итогами остальных лиг. Пустой список = эксперимент выключен.
    EXPERIMENT_LEAGUE_IDS = [187]    # Алжир: Ligue 2 (линия Pinnacle есть с сезона 26/27)
    # Новые лиги «всем списком» (29.12.2026): те, у кого 29–30.12 были матчи с линией Pinnacle.
    # Свой общий счёт: exp_new (до матча) и exp_new_live (лайв). Пуши о падении линии по ним не шлём.
    EXPERIMENT_WIDE_LEAGUE_IDS = [
        41, 42, 43, 50, 59,      # Англия: Лига 1, Лига 2, Национальная лига, её север, Северная премьер-лига
        408, 95,                 # Сев. Ирландия, Португалия-2
        383, 382, 496, 384,      # Израиль: высшая, Леумит, Алеф, Кубок
        186, 514, 516,           # Алжир: высшая, Кубок, Суперкубок (вторая лига — в EXPERIMENT_LEAGUE_IDS)
        200, 233, 887,           # Марокко, Египет, Египет-2
        301, 307, 308,           # ОАЭ, Саудовская Аравия, Саудовская Аравия-2
        188, 190, 296,           # Австралия, Австралия (женщины), Таиланд
    ]

    LINE_MOVEMENT_SNAPSHOT_INTERVAL_MIN = 30    # как часто снимать кэфы (мин)
    LINE_MOVEMENT_SNAPSHOT_DAYS_AHEAD = 1       # сегодня + N дней вперёд (МСК)
    LINE_MOVEMENT_SNAPSHOT_HEARTBEAT_MIN = 25   # писать снимок, даже если кэф не изменился

    LINE_MOVEMENT_LEAGUE_WHITELIST = [
        'Premier League',   # АПЛ (Англия) - ROI +18.1%
        'Super League',     # Греция - ROI +26.1%
        'Eredivisie',       # Нидерланды - ROI +7.5%
        'Primeira Liga',    # Португалия - ROI +2.6%
        'Pro League',       # Бельгия - ROI +2.2%
        'Championship',     # Шотландия (D2) - ROI +15.0% ★ ДОБАВЛЕНО
    ]

    # ============================================================
    # === VALUE ===
    # ============================================================
    VALUE_MIN_ODDS = 2.50
    VALUE_MIN_EV = 12
    VALUE_MIN_PROB = 42
    VALUE_MIN_XG_DIFF = 0.3
    VALUE_MAX_RESULTS = 5   
    VALUE_MAX_PROB = 80
    VALUE_MAX_RATIO = 2.2

    # ============================================================
    # ★ KELLY CRITERION (Защита банка)
    # ============================================================
    KELLY_ENABLED = True
    KELLY_FRACTION = 0.20      
    KELLY_MAX_PCT = 0.05       
    KELLY_MIN_PCT = 0.02
    KELLY_MIN_STAKE = 1.0

    KELLY_BUCKET_FACTORS = {
        (0, 75):   1.0,
        (75, 80):  0.85,
        (80, 85):  0.65,
        (85, 100): 0.45,
    }

    @classmethod
    def get_kelly_bucket_factor(cls, prob_pct):
        for (lo, hi), factor in cls.KELLY_BUCKET_FACTORS.items():
            if lo <= prob_pct < hi:
                return factor
        return 1.0

    # ============================================================
    # ★ CLV-ФИЛЬТР
    # ============================================================
    CLV_FILTER_ENABLED = True
    CLV_LOOKBACK_DAYS = 30
    CLV_MIN_SAMPLES = 20
    CLV_CACHE_TTL = 600

    CLV_EXCELLENT_THRESHOLD = 2.0
    CLV_GOOD_THRESHOLD = 0.0
    CLV_WEAK_THRESHOLD = -3.0

    CLV_MULT_EXCELLENT = 1.5
    CLV_MULT_NORMAL = 1.0
    CLV_MULT_WEAK = 0.5
    CLV_SKIP_CRITICAL = False

    # ============================================================
    # ★ LIVE-СТРАНИЦА (⚡) 
    # ============================================================
    LIVE_HOURS_BEFORE = 2
    LIVE_MINUTES_AFTER = 120
    LIVE_REFRESH_SEC = 10        
    LIVE_BATCH_ENABLED = True
    LIVE_CACHE_TTL_LIVE = 30
    LIVE_CACHE_TTL_SOON = 300
    LIVE_CACHE_TTL_FINAL = 3600
    LIVE_MAX_MATCHES = 50        

    LIVE_SPARKLINE_ENABLED = True
    LIVE_SPARKLINE_POINTS = 10
    LIVE_SPARKLINE_MARKET = '1X2'
    LIVE_SPARKLINE_SELECTION = '1'

    # ============================================================
    # === ★ СТРАНЫ ДЛЯ АВТОПОСТРОЕНИЯ СПИСКА ЛИГ (Расширено до 35 стран) ===
    # ============================================================
    LEAGUE_COUNTRIES = [
        # Топ-5 Европы
        'England', 'Spain', 'Germany', 'Italy', 'France',
        # Западная Европа
        'Netherlands', 'Portugal', 'Belgium',
        # Скандинавия
        'Norway', 'Sweden', 'Denmark', 'Finland',
        # Центральная и Восточная Европа
        'Turkey', 'Poland', 'Czech-Republic', 'Croatia', 'Serbia',
        'Romania', 'Bulgaria', 'Greece', 'Ukraine', 'Russia',
        'Switzerland', 'Austria',
        # Британские острова
        'Scotland', 'Ireland',
        # Америка
        'Brazil', 'Argentina', 'Mexico', 'USA', 'Colombia', 'Chile',
        # Азия и Океания
        'Japan', 'South-Korea', 'China', 'Australia', 'Saudi-Arabia',
        # Африка
        'Egypt', 'Morocco', 'South-Africa',
        # Мировые турниры
        'World',
    ]

    # ============================================================
    # === ★ WHITELIST (Расширено до ~130 лиг) ===
    # ============================================================
    WHITELIST_LEAGUES = [
        # --- Англия ---
        'premier league', 'championship', 'efl league one', 'league one', 'league two',
        # --- Испания ---
        'la liga', 'laliga', 'segunda división', 'segunda division', 'la liga 2', 'primera federación', 'primera federacion',
        # --- Германия ---
        'bundesliga', '2. bundesliga', '3. liga',
        # --- Италия ---
        'serie a', 'serie b', 'serie c',
        # --- Франция ---
        'ligue 1', 'ligue 2', 'national',
        # --- Голландия / Португалия / Бельгия ---
        'eredivisie', 'eerste divisie',
        'primeira liga', 'liga portugal', 'segunda liga',
        'pro league', 'challenger pro league',
        # --- Турция / Греция ---
        'süper lig', 'super lig', 'tff 1. lig', 'super league 2',
        # --- Скандинавия (Норвегия, Швеция, Дания, Финляндия) ---
        'eliteserien', 'obos-ligaen',
        'allsvenskan', 'superettan',
        'superliga', '1. division',
        'veikkausliiga', 'ykkonen',
        # --- Восточная Европа (Польша, Чехия, Хорватия, Сербия) ---
        'ekstraklasa', 'i liga',
        'fortuna liga', 'fnl',
        'hnl', '2. hnl',
        'super liga srbije', 'prva liga srbije',
        # --- Румыния / Болгария / Венгрия / Словакия / Словения ---
        'liga i', 'liga 1',
        'parva liga', 'first league',
        'nb i', 'nemzeti bajnoksag',
        'super liga', 'slovak super liga',
        'prva liga', 'slovenian prva liga',
        # --- Украина / Россия ---
        'premier league ukraine', 'persha liga',
        'рпл', 'russian premier league', 'первая лига', 'вторая лига б',
        # --- Швейцария / Австрия ---
        'super league', 'challenge league',
        'bundesliga austria', '2. liga',
        # --- Шотландия / Ирландия ---
        'premiership', 'scottish championship', 'league one scotland',
        'league of ireland', 'premier division ireland',
        # --- Америка (Бразилия, Аргентина, Мексика, США, Колумбия, Чили) ---
        'brasileirão', 'brasileirao', 'serie b brazil',
        'argentina primera', 'liga profesional', 'primera nacional',
        'liga mx', 'liga de expansion mx',
        'mls', 'major league soccer', 'usl championship',
        'primera a', 'liga betplay',
        'primera division', 'primera b',
        # --- Азия и Океания (Япония, Корея, Китай, Австралия, Саудовская Аравия) ---
        'j1 league', 'j2 league',
        'k league 1', 'k league 2',
        'chinese super league', 'china league one',
        'a-league',
        'saudi pro league', 'saudi first division',
        # --- Африка (Египет, Марокко, ЮАР) ---
        'egyptian premier', 'botola pro', 'south africa premier',
        # --- Международные турниры ---
        'champions league', 'uefa champions', 'europa league', 'uefa europa',
        'conference league', 'uefa europa conference',
        'nations league', 'uefa nations', 'world cup', 'wc qualification',
        'euro championship', 'euro qualification',
        'friendlies', 'international', 'copa libertadores', 'copa sudamericana',
    ]

    # ============================================================
    # === BLACKLIST ===
    # ============================================================
    BLACKLIST_LEAGUES = [
        'isthmian', 'northern premier', 'southern league',
        'county league', 'combined counties',
        'united counties', 'premier division', # Осторожно с Ирландией, но обычно отсеивает мусор
        'division one', 'division two',
        'championship north', 'championship south',
        'east counties', 'wessex league', 'western league',
        'northern counties east', 'northern counties west',
        'essex senior', 'hellenic league', 'midland league',
        'north west counties', 'spartan south midlands',
        'southern counties east', 'southern combination',
        'wessex football league', 'yorkshire league',
        ' ii', ' b ', 'reserve', 'reserves',
        'mls next pro', 'usl league', 'usl championship', 'next pro',
        'u19', 'u20', 'u21', 'u23', 'u18', 'u17',
        'youth', 'academy', 'junior', 'primavera',
        'women', 'womens', 'femenina', 'feminine', 'female', 'frauen',
        'primera b', 'primera c', 'primera d',
        'serie d',
        'regionalliga', 'oberliga', 'landesliga', 'verbandsliga',
        'torneo federal', 'torneo argentino',
        'prim b', 'prim c', 'prim d',
        'lpf', 'primera nacional',
        'segunda federación', 'tercera federación',
        'national 2', 'national 3', 'championnat national',
        'ii liga', 'iii liga',
        'copa paulista', 'carioca', 'gaúcho', 'mineiro',
        'baiano', 'pernambucano', 'cearense', 'paranaense',
        'capixaba', 'catarinense', 'potiguar', 'goiano',
        'amazonense', 'matogrossense', 'paraibano',
        'piauiense', 'sergipano', 'maranhense', 'acreano',
        'tocantinense', 'rondoniense', 'sul-matogrossense',
        'amapaense', 'brasiliense', 'candango', 'paraense',
        'persha liga', 'j2 league', 'j3 league',
        'k league 1', 'k league 2',
        'colombia primera a', 'chile primera', 'nb i',
        'ecuador serie a', 'вторая лига а', 'super league 2',
        'prva liga', 'egyptian premier',
        'uruguay primera', 'northern ireland', 'welsh premier',
        'irish premier', # Убрал 'first division'
    ]

    # ============================================================
    # ★ ТМ 2.5
    # ============================================================
    MAX_TM25_BETS = 5
    TM25_XG_MIN = 0.8
    TM25_XG_MAX = 3.0
    TM25_TOP_LEAGUE_EV = 35

    PREMIUM_MIN_EV = 25
    PREMIUM_MIN_PROB = 58
    PREMIUM_XG_MIN = 1.0
    PREMIUM_XG_MAX = 2.8

    STANDARD_MIN_EV = 20
    STANDARD_MIN_PROB = 56
    STANDARD_XG_MIN = 1.2
    STANDARD_XG_MAX = 2.8

    TM25_USE_KELLY = True
    TM25_INCLUDE_INTERNATIONAL = False
    TM25_FORM_FILTER = True
    TM25_H2H_FILTER = True
    TM25_MIN_H2H_MATCHES = 3
    TM25_H2H_AVG_MAX = 2.8
    TM25_LEAGUE_WHITELIST = [
        'Serie A', 'Serie B', 'La Liga 2', 'Primera Federación',
        'Ligue 2', 'Championship', 'League One',
        'Ekstraklasa', 'I Liga', 'Superliga', '1. Division',
        'Eliteserien', 'OBOS-ligaen',
        'HNL', '2. HNL', 'Super League', 'Challenge League',
        'РПЛ', 'Первая Лига', 'Вторая Лига Б',
    ]
    TM25_LEAGUE_BONUS = 5
    TM25_MAX_LEAGUE_BETS = 2
    TM25_FORM_UNDER_REQUIRED = False
    
    TOP_LEAGUES = ['Premier League', 'La Liga', 'Bundesliga', 'Serie A', 'Ligue 1']

    # ============================================================
    # === МАППИНГ ЛИГ ДЛЯ ODDS API (Оставлено на случай) ===
    # ============================================================
    ODDS_SPORT_MAP = {}

    # ============================================================
    # ★ СТРАНА + ФЛАГ ПО LEAGUE_ID 
    # ============================================================
    LEAGUE_COUNTRY = {
        2:   ("Европа", "🇪🇺"), 3:   ("Европа", "🇪🇺"), 848: ("Европа", "🇪🇺"),
        39:  ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"), 40:  ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"), 41:  ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"),
        42:  ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"),
        140: ("Испания", "🇪🇸"), 141: ("Испания", "🇪🇸"), 142: ("Испания", "🇪🇸"),
        78:  ("Германия", "🇩🇪"), 79:  ("Германия", "🇩🇪"), 80:  ("Германия", "🇩🇪"),
        135: ("Италия", "🇮🇹"), 136: ("Италия", "🇮🇹"), 137: ("Италия", "🇮🇹"),
        61:  ("Франция", "🇫🇷"), 62:  ("Франция", "🇫🇷"), 63:  ("Франция", "🇫🇷"),
        88:  ("Нидерланды", "🇳🇱"), 89:  ("Нидерланды", "🇳🇱"),
        94:  ("Португалия", "🇵🇹"), 95:  ("Португалия", "🇵🇹"),
        144: ("Бельгия", "🇧🇪"), 145: ("Бельгия", "🇧🇪"),
        203: ("Турция", "🇹🇷"), 204: ("Турция", "🇹🇷"),
        333: ("Украина", "🇺🇦"), 334: ("Украина", "🇺🇦"),
        106: ("Польша", "🇵🇱"), 107: ("Польша", "🇵🇱"),
        119: ("Дания", "🇩🇰"), 120: ("Дания", "🇩🇰"),
        164: ("Норвегия", "🇳🇴"), 165: ("Норвегия", "🇳🇴"),
        166: ("Хорватия", "🇭🇷"), 167: ("Хорватия", "🇭🇷"),
        206: ("Швейцария", "🇨🇭"), 207: ("Швейцария", "🇨🇭"),
        187: ("Алжир", "🇩🇿"), 218: ("Австрия", "🇦🇹"),
        197: ("Греция", "🇬🇷"), 198: ("Греция", "🇬🇷"),
        261: ("Чехия", "🇨🇿"), 345: ("Чехия", "🇨🇿"),
        113: ("Швеция", "🇸🇪"),
        71:  ("Бразилия", "🇧🇷"), 128: ("Аргентина", "🇦🇷"), 253: ("США", "🇺🇸"),
        262: ("Мексика", "🇲🇽"),
        150: ("Япония", "🇯🇵"), 169: ("Китай", "🇨🇳"), 307: ("Саудовская Аравия", "🇸🇦"),
        276: ("ЮАР", "🇿🇦"), 278: ("Марокко", "🇲🇦"),
        183: ("Австралия", "🇦🇺"), 189: ("Австралия", "🇦🇺"),
        235: ("Россия", "🇷🇺"), 236: ("Россия", "🇷🇺"), 238: ("Россия", "🇷🇺"),
        179: ("Шотландия", "🏴󠁧󠁢󠁳󠁣󠁴󠁿"),
        180: ("Шотландия", "🏴󠁧󠁢󠁳󠁣󠁴󠁿"),
        182: ("Шотландия", "🏴󠁧󠁢󠁳󠁣󠁴󠁿"),
        5:   ("Европа", "🇪🇺"),
        29:  ("Мир", "🌍"), 30:  ("Азия", "🌏"), 31:  ("Африка", "🌍"),
        32:  ("Европа", "🇪🇺"), 33:  ("Ю. Америка", "🌎"), 34:  ("Океания", "🌏"),
        35:  ("С. Америка", "🌎"),
        960: ("Европа", "🇪🇺"), 10:  ("Мир", "🌍"), 1:   ("Мир", "🏆"), 4:   ("Европа", "🏆"),
        45:  ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"), 48:  ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"),
        143: ("Испания", "🇪🇸"), 81:  ("Германия", "🇩🇪"), 66:  ("Франция", "🇫🇷"),
        188: ("Австралия", "🇦🇺"), 286: ("Сербия", "🇷🇸"), 283: ("Румыния", "🇷🇴"),
        172: ("Болгария", "🇧🇬"), 272: ("Венгрия", "🇭🇺"), 332: ("Словакия", "🇸🇰"),
        373: ("Словения", "🇸🇮"), 239: ("Колумбия", "🇨🇴"), 240: ("Колумбия", "🇨🇴"),
        265: ("Чили", "🇨🇱"), 266: ("Чили", "🇨🇱"), 299: ("Эквадор", "🇪🇨"),
        301: ("ОАЭ", "🇦🇪"), 370: ("Парагвай", "🇵🇾"), 339: ("Коста-Рика", "🇨🇷"),
        342: ("Уругвай", "🇺🇾"), 131: ("Аргентина", "🇦🇷"), 132: ("Аргентина", "🇦🇷"),
        151: ("Япония", "🇯🇵"), 170: ("Китай", "🇨🇳"), 308: ("Саудовская Аравия", "🇸🇦"),
        292: ("Ю. Корея", "🇰🇷"), 296: ("Таиланд", "🇹🇭"), 323: ("Индия", "🇮🇳"),
        43:  ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"), 50: ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"), 59: ("Англия", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"),
        408: ("Северная Ирландия", "🇬🇧"), 383: ("Израиль", "🇮🇱"), 186: ("Алжир", "🇩🇿"),
        382: ("Израиль", "🇮🇱"), 496: ("Израиль", "🇮🇱"), 384: ("Израиль", "🇮🇱"),
        514: ("Алжир", "🇩🇿"), 516: ("Алжир", "🇩🇿"),
        200: ("Марокко", "🇲🇦"), 887: ("Египет", "🇪🇬"), 190: ("Австралия", "🇦🇺"),
        233: ("Египет", "🇪🇬"), 98:  ("Япония", "🇯🇵"), 99:  ("Япония", "🇯🇵"),
        9:   ("Ю. Америка", "🌎"), 11:  ("С. Америка", "🌎"),
    }

    # ============================================================
    # ★ ТУРНИРЫ СБОРНЫХ
    # ============================================================
    INTERNATIONAL_LEAGUES = [5, 29, 30, 31, 32, 33, 34, 35, 960, 10, 1, 4]

    # ============================================================
    # ★ ЛИГИ (Резервный список, если USE_API_LEAGUES = False)
    # ============================================================
    # ★ Поиск матчей: лиги Line Movement + лиги рыночных стратегий + эксперимент
    LEAGUES = sorted(set(LINE_MOVEMENT_LEAGUE_IDS) | set(MARKET_LEAGUE_IDS) | set(EXPERIMENT_LEAGUE_IDS)
                     | set(EXPERIMENT_WIDE_LEAGUE_IDS))

    # ★ Еврокубки: без фильтра по месту в таблице (в общем этапе ЛЧ 36 команд).
    #   Line Movement их не берёт — у него свой список LINE_MOVEMENT_LEAGUE_IDS.
    CUP_LEAGUES = sorted({2, 3, 848} & set(MARKET_LEAGUE_IDS))

    # ============================================================
    # ★ LEAGUE_NAMES (Резервный список)
    # ============================================================
    LEAGUE_NAMES = {
        2: "UEFA Champions League", 3: "UEFA Europa League", 848: "UEFA Europa Conference League",
        39: "Premier League", 40: "Championship", 41: "League One", 42: "League Two", 45: "FA Cup", 48: "League Cup",
        140: "La Liga", 141: "La Liga 2", 143: "Copa del Rey",
        78: "Bundesliga", 79: "2. Bundesliga", 81: "DFB Pokal",
        135: "Serie A", 136: "Serie B", 137: "Coppa Italia",
        61: "Ligue 1", 62: "Ligue 2", 66: "Coupe de France",
        88: "Eredivisie", 89: "Eerste Divisie", 94: "Primeira Liga", 95: "Segunda Liga",
        144: "Pro League", 145: "Challenger Pro League", 203: "Süper Lig", 204: "TFF 1. Lig",
        235: "РПЛ", 236: "Первая Лига", 333: "Premier League Ukraine", 334: "Persha Liga",
        179: "Premiership", 180: "Championship", 187: "Ligue 2 Algeria", 218: "Bundesliga Austria", 188: "A-League", 190: "A-League Women",
        43: "National League", 50: "National League North", 59: "Northern Premier League",
        408: "Premiership Northern Ireland", 383: "Ligat Ha'al", 382: "Liga Leumit", 496: "Liga Alef",
        384: "State Cup Israel", 514: "Coupe Nationale Algeria", 516: "Super Cup Algeria", 186: "Ligue 1 Algeria", 200: "Botola Pro",
        887: "Second League Egypt", 308: "Division 1 Saudi Arabia",
        206: "Super League", 207: "Challenge League", 198: "Super League 2", 197: "Super League",
        261: "National Division", 345: "FNL", 106: "Ekstraklasa", 107: "I Liga",
        119: "Superliga", 120: "1. Division", 164: "Eliteserien", 165: "OBOS-ligaen",
        113: "Allsvenskan", 114: "Superettan", 166: "HNL", 167: "2. HNL",
        286: "Super Liga", 283: "Liga 1", 172: "First League", 272: "NB I",
        332: "Super Liga", 373: "Prva Liga",
        71: "Serie A", 128: "Primera Division", 253: "MLS", 254: "USL League One", 255: "USL Championship", 262: "Liga MX",
        239: "Primera A", 265: "Primera Division", 299: "Primera Division", 301: "Pro League UAE",
        370: "Primera Division", 339: "Liga Nacional", 342: "Primera Division",
        131: "Primera B Metropolitana", 132: "Primera C",
        150: "J1 League", 151: "J2 League", 169: "Super League", 307: "Saudi Pro League", 292: "K League 1", 296: "Thai League 1", 323: "Indian Super League",
        98: "J1 League", 99: "J2 League",
        276: "Premier League", 278: "Botola Pro", 233: "Premier League Egypt",
        189: "A-League",
        5: "UEFA Nations League", 1: "World Cup", 4: "Euro Championship",
        29: "WC Qualification", 30: "WC Qualification Asia", 31: "WC Qualification Africa",
        32: "WC Qualification Europe", 33: "WC Qualification South America",
        34: "WC Qualification Oceania", 35: "WC Qualification CONCACAF",
        960: "Euro Qualification", 10: "Friendlies", 9: "Copa America", 11: "Gold Cup",
    }

    CITY_COORDS = {
        "London": (51.5074, -0.1278), "Manchester": (53.4808, -2.2426),
        "Liverpool": (53.4084, -2.9916), "Birmingham": (52.4862, -1.8904),
        "Leeds": (53.8008, -1.5491), "Newcastle": (54.9783, -1.6178),
        "Madrid": (40.4168, -3.7038), "Barcelona": (41.3851, 2.1734),
        "Seville": (37.3891, -5.9845), "Valencia": (39.4699, -0.3763),
        "Bilbao": (43.2630, -2.9350),
        "Munich": (48.1351, 11.5820), "Berlin": (52.5200, 13.4050),
        "Dortmund": (51.5136, 7.4653), "Hamburg": (53.5511, 9.9937),
        "Frankfurt": (50.1109, 8.6821), "Cologne": (50.9375, 6.9603),
        "Milan": (45.4642, 9.1900), "Rome": (41.9028, 12.4964),
        "Turin": (45.0703, 7.6869), "Naples": (40.8518, 14.2681),
        "Florence": (43.7696, 11.2558),
        "Paris": (48.8566, 2.3522), "Marseille": (43.2965, 5.3698),
        "Lyon": (45.7640, 4.8357), "Lille": (50.6292, 3.0573),
        "Amsterdam": (52.3676, 4.9041), "Rotterdam": (51.9244, 4.4777),
        "Lisbon": (38.7223, -9.1393), "Porto": (41.1579, -8.6291),
        "Istanbul": (41.0082, 28.9784), "Ankara": (39.9334, 32.8597),
        "Glasgow": (55.8642, -4.2518), "Edinburgh": (55.9533, -3.1883),
        "Copenhagen": (55.6761, 12.5683), "Oslo": (59.9139, 10.7522),
        "Stockholm": (59.3293, 18.0686), "Warsaw": (52.2297, 21.0122),
        "Kyiv": (50.4501, 30.5234),
        "Moscow": (55.7558, 37.6173), "Saint Petersburg": (59.9311, 30.3609),
        "Zagreb": (45.8150, 15.9819), "Vienna": (48.2082, 16.3738),
        "Zurich": (47.3769, 8.5417), "Athens": (37.9838, 23.7275),
        "Prague": (50.0755, 14.4378),
        "Rio de Janeiro": (-22.9068, -43.1729), "Sao Paulo": (-23.5505, -46.6333),
        "Buenos Aires": (-34.6037, -58.3816),
        "Mexico City": (19.4326, -99.1332),
        "New York": (40.7128, -74.0060), "Los Angeles": (34.0522, -118.2437),
        "Tokyo": (35.6762, 139.6503),
        "Riyadh": (24.7136, 46.6753), "Jeddah": (21.4858, 39.1925),
        "Doha": (25.2854, 51.5310), "Dubai": (25.2048, 55.2708),
        "Johannesburg": (-26.2041, 28.0473), "Cape Town": (-33.9249, 18.4241),
        "Cairo": (30.0444, 31.2357),
    }

    # ============================================================
    # === API-МЕТОДЫ ===
    # ============================================================
    @classmethod
    def build_leagues_from_api(cls, season=None):
        if not cls.FOOTBALL_API_KEY:
            print("⚠️ Нет FOOTBALL_API_KEY — резервный список.")
            return False
        headers = {
            'x-apisports-key': cls.FOOTBALL_API_KEY,
            'x-rapidapi-host': 'v3.football.api-sports.io'
        }
        season = season or cls.USE_SEASON
        leagues, names = [], {}

        EXCLUDE_WORDS = [
            'women', 'womens', 'femenina', 'feminine', 'female', 'frauen',
            'u19', 'u20', 'u21', 'u23', 'u18', 'u17',
            'youth', 'reserve', 'academy', 'junior', 'primavera',
            'isthmian', 'northern premier', 'southern league',
            'county league', 'combined counties',
            'premier division', 'division one', 'division two',
            'championship north', 'championship south',
            'east counties', 'wessex league', 'western league',
            'northern counties east', 'northern counties west',
            'essex senior', 'hellenic league', 'midland league',
            'north west counties', 'spartan south midlands',
            'southern counties east', 'southern combination',
            'yorkshire league',
            'primera b', 'primera c', 'primera d',
            'serie d',
            'regionalliga', 'oberliga', 'landesliga', 'verbandsliga',
            'torneo federal', 'torneo argentino',
            'prim b', 'prim c', 'prim d',
            'lpf', 'primera nacional',
            'segunda federación', 'tercera federación',
            'amateur', 'npl', 'nsw', 'victoria', 'queensland',
            'south australia',
            'k4', 'k5', 'k6', 'k7',
            'copa paulista', 'carioca', 'gaúcho', 'mineiro',
            'baiano', 'pernambucano', 'cearense', 'paranaense',
            'national 2', 'national 3',
            'championnat national', 'cfa',
            'ii liga', 'iii liga',
        ]

        whitelist = cls.WHITELIST_LEAGUES

        for country in cls.LEAGUE_COUNTRIES:
            try:
                r = requests.get(
                    f"{cls.FOOTBALL_API_URL}/leagues",
                    headers=headers,
                    params={'country': country, 'season': season},
                    timeout=cls.REQUEST_TIMEOUT
                )
                if r.status_code != 200:
                    print(f"⚠️ {country}: HTTP {r.status_code}")
                    continue

                for item in r.json().get('response', []):
                    lg = item.get('league', {})
                    lid, lname = lg.get('id'), lg.get('name')
                    if not lid or not lname:
                        continue

                    lname_lower = lname.lower()

                    if lg.get('type') == 'Cup':
                        if not any(x in lname_lower for x in [
                            'champions league', 'europa league', 'conference league'
                        ]):
                            continue

                    if any(w in lname_lower for w in EXCLUDE_WORDS):
                        continue

                    if not any(good in lname_lower for good in whitelist):
                        continue

                    leagues.append(lid)
                    names[lid] = lname

                print(f"✅ {country}: OK")
            except Exception as e:
                print(f"❌ {country}: {e}")

        if leagues:
            cls.LEAGUES = sorted(set(leagues))
            cls.LEAGUE_NAMES = names
            print(f"🔄 Из API: {len(cls.LEAGUES)} лиг (после whitelist)")
            return True
        print("⚠️ API пусто — резервный список.")
        return False

    @classmethod
    def init_db(cls):
        db_dir = os.path.dirname(cls.DATABASE_URL)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)
        conn = sqlite3.connect(cls.DATABASE_URL)
        cur = conn.cursor()
        cur.executescript("""
            CREATE TABLE IF NOT EXISTS predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT, league TEXT, home TEXT, away TEXT,
                market TEXT, pick TEXT, odds REAL, confidence REAL,
                engine TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                result TEXT
            );
            CREATE TABLE IF NOT EXISTS cache (
                key TEXT PRIMARY KEY, value TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()
        conn.close()
        print(f"🗄️ БД: {cls.DATABASE_URL}")

    @classmethod
    def get_weather(cls, lat, lon):
        if not cls.WEATHER_ENABLED:
            return None
        try:
            r = requests.get(
                f"{cls.WEATHER_API_URL}/weather",
                params={'lat': lat, 'lon': lon, 'appid': cls.WEATHER_API_KEY, 'units': 'metric'},
                timeout=cls.REQUEST_TIMEOUT
            )
            if r.status_code == 200:
                d = r.json()
                return {
                    'temp': d['main']['temp'],
                    'wind': d['wind']['speed'],
                    'rain': d.get('rain', {}).get('1h', 0),
                    'desc': d['weather'][0]['description'],
                }
        except Exception as e:
            print(f"❌ Погода: {e}")
        return None

    @classmethod
    def get_weather_for_city(cls, city):
        if not cls.WEATHER_ENABLED or not city:
            return None
        coords = cls.CITY_COORDS.get(city)
        if not coords:
            return None
        return cls.get_weather(coords[0], coords[1])

    @classmethod
    def get_clv_multiplier(cls, avg_clv, samples):
        """Возвращает (multiplier, skip, status) для CLV-фильтра."""
        if not cls.CLV_FILTER_ENABLED:
            return (1.0, False, 'disabled')
        if samples < cls.CLV_MIN_SAMPLES:
            return (1.0, False, 'insufficient_data')
        if avg_clv > cls.CLV_EXCELLENT_THRESHOLD:
            return (cls.CLV_MULT_EXCELLENT, False, 'excellent')
        if avg_clv > cls.CLV_GOOD_THRESHOLD:
            return (cls.CLV_MULT_NORMAL, False, 'good')
        if avg_clv > cls.CLV_WEAK_THRESHOLD:
            return (cls.CLV_MULT_WEAK, False, 'weak')
        return (cls.CLV_MULT_WEAK, cls.CLV_SKIP_CRITICAL, 'critical')

    @classmethod
    def is_tm25_league_whitelisted(cls, league_name):
        if not league_name:
            return False
        return any(l.lower() in league_name.lower() for l in cls.TM25_LEAGUE_WHITELIST)

    @classmethod
    def is_btts_league_whitelisted(cls, league_name):
        if not league_name:
            return False
        return any(l.lower() in league_name.lower() for l in cls.BTTS_LEAGUE_WHITELIST)

    @classmethod
    def is_btts_league_blacklisted(cls, league_name):
        if not league_name:
            return False
        return any(l.lower() in league_name.lower() for l in cls.BTTS_LEAGUE_BLACKLIST)

    @classmethod
    def is_lm_league_whitelisted(cls, league_name):
        if not league_name:
            return False
        return any(l.lower() in league_name.lower() for l in cls.LINE_MOVEMENT_LEAGUE_WHITELIST)

    @classmethod
    def is_lm_league_blacklisted(cls, league_name):
        if not league_name:
            return False
        return any(l.lower() in league_name.lower() for l in cls.LINE_MOVEMENT_LEAGUE_BLACKLIST)

    @classmethod
    def get_x2_prob_bonus(cls, side):
        if side == 'X2':
            return cls.X2_HOME_BONUS
        elif side == '1X':
            return -cls.X2_AWAY_PENALTY
        return 0.0

    @classmethod
    def check(cls):
        missing = []
        if not cls.TELEGRAM_TOKEN: missing.append("TELEGRAM_TOKEN")
        if not cls.ADMIN_CHAT_ID: missing.append("ADMIN_CHAT_ID")
        if not cls.FOOTBALL_API_KEY: missing.append("FOOTBALL_API_KEY")
        if missing:
            print(f"⚠️ Отсутствуют: {', '.join(missing)}")
        else:
            print("✅ Все ключи загружены!")
        print(f"🌦️ Погода: {'вкл' if cls.WEATHER_ENABLED else 'выкл'}")
        print(f"🧠 PREDICTION_ENGINE: {cls.PREDICTION_ENGINE}")
        print(f"🤖 LLM: {'вкл' if cls.LLM_ENABLED else 'выкл'} ({cls.LLM_PROVIDER}) | модель: {cls.LLM_MODEL}")
        print(f"📅 Сезон: {cls.USE_SEASON}")
        print(f"🗄️ БД: {cls.DATABASE_URL}")
        print(f"🚫 Чёрный список лиг: {len(cls.BLACKLIST_LEAGUES)} записей")
        print(f"✅ Белый список лиг: {len(cls.WHITELIST_LEAGUES)} записей")
        print(f"🌍 Стран для поиска: {len(cls.LEAGUE_COUNTRIES)}")
        print(f"🏳️ Стран в LEAGUE_COUNTRY: {len(cls.LEAGUE_COUNTRY)}")
        print(f"🌐 Турниров сборных: {len(cls.INTERNATIONAL_LEAGUES)}")
        print(f"⚡ LIVE: окно -{cls.LIVE_MINUTES_AFTER}м .. +{cls.LIVE_HOURS_BEFORE}ч | refresh {cls.LIVE_REFRESH_SEC}с")
        print(f"")
        print(f"💰 KELLY: {'вкл' if cls.KELLY_ENABLED else 'выкл'} | "
              f"fraction={cls.KELLY_FRACTION} | cap={cls.KELLY_MAX_PCT*100}% | min={cls.KELLY_MIN_PCT*100}%")
        print(f"📊 CLV-ФИЛЬТР: {'вкл' if cls.CLV_FILTER_ENABLED else 'выкл'} | "
              f"lookback={cls.CLV_LOOKBACK_DAYS}д | min_samples={cls.CLV_MIN_SAMPLES}")
        print(f"   • CLV > {cls.CLV_EXCELLENT_THRESHOLD}% → ×{cls.CLV_MULT_EXCELLENT}")
        print(f"   • CLV > {cls.CLV_GOOD_THRESHOLD}% → ×{cls.CLV_MULT_NORMAL}")
        print(f"   • CLV > {cls.CLV_WEAK_THRESHOLD}% → ×{cls.CLV_MULT_WEAK}")
        print(f"   • CLV < {cls.CLV_WEAK_THRESHOLD}% → {'SKIP' if cls.CLV_SKIP_CRITICAL else 'x'+str(cls.CLV_MULT_WEAK)}")
        print(f"")
        print(f"⚽ ТМ 2.5: PREMIUM EV>={cls.PREMIUM_MIN_EV}% Prob>={cls.PREMIUM_MIN_PROB}% | "
              f"STANDARD EV>={cls.STANDARD_MIN_EV}% Prob>={cls.STANDARD_MIN_PROB}%")
        print(f"   • STANDARD xG: {cls.STANDARD_XG_MIN}..{cls.STANDARD_XG_MAX}")
        print(f"   • Kelly={cls.TM25_USE_KELLY} | сборные={cls.TM25_INCLUDE_INTERNATIONAL}")
        print(f"   • Лиг-whitelist: {len(cls.TM25_LEAGUE_WHITELIST)} | bonus EV +{cls.TM25_LEAGUE_BONUS}%")
        print(f"   • Лимит на лигу: {cls.TM25_MAX_LEAGUE_BETS}")
        print(f"")
        print(f"⚽ BTTS (Обе Забьют): {'вкл' if cls.BTTS_ENABLED else 'выкл'} | "
              f"max={cls.BTTS_MAX_BETS} | кэф {cls.BTTS_MIN_ODDS}-{cls.BTTS_MAX_ODDS}")
        print(f"   • EV>={cls.BTTS_MIN_EV}% | Prob>={cls.BTTS_MIN_PROB}% | "
              f"xG each>={cls.BTTS_MIN_XG_EACH} | total>={cls.BTTS_MIN_TOTAL_XG}")
        print(f"   • Whitelist: {len(cls.BTTS_LEAGUE_WHITELIST)} | "
              f"Blacklist: {len(cls.BTTS_LEAGUE_BLACKLIST)} | bonus +{cls.BTTS_LEAGUE_BONUS}%")
        print(f"   • Форма-фильтр={cls.BTTS_FORM_FILTER} | "
              f"H2H-фильтр={cls.BTTS_H2H_FILTER} | сборные={cls.BTTS_INCLUDE_INTERNATIONAL}")
        print(f"")
        print(f"📈 LINE MOVEMENT: {'вкл' if cls.LINE_MOVEMENT_ENABLED else 'выкл'} | "
              f"max={cls.LINE_MOVEMENT_MAX_BETS} | окно {cls.LINE_MOVEMENT_HOURS_BEFORE}ч")
        print(f"   • Падение: {cls.LINE_MOVEMENT_MIN_DROP_PCT}% .. {cls.LINE_MOVEMENT_MAX_DROP_PCT}% | "
              f"trade={cls.LINE_MOVEMENT_TRADE_DROPS}")
        print(f"   • Рост: {cls.LINE_MOVEMENT_MIN_RISE_PCT}% .. {cls.LINE_MOVEMENT_MAX_RISE_PCT}% | "
              f"trade={cls.LINE_MOVEMENT_TRADE_RISES}")
        print(f"   • Снимков: {cls.LINE_MOVEMENT_MIN_SNAPSHOTS}..{cls.LINE_MOVEMENT_MAX_SNAPSHOTS} | "
              f"типы: {cls.LINE_MOVEMENT_BET_TYPES}")
        print(f"   • Кэф: {cls.LINE_MOVEMENT_MIN_ODDS}-{cls.LINE_MOVEMENT_MAX_ODDS} | "
              f"stake={cls.LINE_MOVEMENT_STAKE_PCT*100}% банка")
        print(f"   • MIN_SPAN_HOURS: {cls.LINE_MOVEMENT_MIN_SPAN_HOURS}ч")
        print(f"   • RLM EPL: min_hours={cls.RLM_EPL_MIN_HOURS}ч | "
              f"min_change={cls.RLM_EPL_MIN_CHANGE_PCT}% | "
              f"require_rise={cls.RLM_EPL_REQUIRE_RISE}")
        print(f"   • Whitelist: {len(cls.LINE_MOVEMENT_LEAGUE_WHITELIST)} лиг | "
              f"Blacklist: {len(cls.LINE_MOVEMENT_LEAGUE_BLACKLIST)} лиг")
        print(f"")
        print(f"🔥 X2: {'вкл' if cls.X2_ENABLED else 'ВЫКЛ'} | позиции >= {cls.X2_MIN_POSITION_DIFF} | "
              f"EV>={cls.X2_MIN_EV}% | Prob>={cls.X2_MIN_PROB}%")
        print(f"   • Дома bonus: +{cls.X2_HOME_BONUS}% | Гости penalty: -{cls.X2_AWAY_PENALTY}%")
        print(f"")
        print(f"🌤️ WEATHER: rain>{cls.WEATHER_SKIP_RAIN_MM}мм / wind>{cls.WEATHER_SKIP_WIND_MS}м/с / "
              f"temp<{cls.WEATHER_SKIP_TEMP_MIN}°C / temp>{cls.WEATHER_SKIP_TEMP_MAX}°C / snow={cls.WEATHER_SKIP_SNOW}")
        print(f"   • xG-штрафы: rain×{cls.WEATHER_RAIN_XG_PENALTY} / "
              f"heavy-rain×{cls.WEATHER_HEAVY_RAIN_XG_PENALTY} / wind×{cls.WEATHER_WIND_XG_PENALTY}")
        cls.init_db()
        print(f"📊 Лиг: {len(set(cls.LEAGUES))}")
        print(f"🏆 Кубков: {len(set(cls.CUP_LEAGUES))}")
        return True


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "check"
    if arg == "check":
        Config.check()
    elif arg == "build_leagues":
        Config.build_leagues_from_api()
    else:
        print("Использование:")
        print("  python -m app.config check          — общая проверка")
        print("  python -m app.config build_leagues  — построить список лиг через API")
