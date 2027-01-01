# -*- coding: utf-8 -*-
"""
Пометка ставок на победу (П1/П2), азиатскую фору и тотал 2.5 «сильная» / «слабая» и две бумажные
стратегии на её основе. Слабые победы бот не ставит, а пишет на бумагу (paper_weak_win); сильные с кэфом чуть
выше честного (от 0%, а не от 2%) записываются как paper_strong_win, такие же форы — как paper_strong_ah. Тоталы только помечаются.

Ставка «кэф выше честного» сильная, если все признаки за команду, на которую ставим:
  деньги: в её последних матчах кэф к началу игры падал больше, чем у соперника
          (сдвиг ln(P1/P2) от открытия к закрытию, вес половинится за 10 матчей), разница > VF_LINE;
  удары:  она бьёт больше, чем ждёт линия, в сравнении с соперником
          (разница ударов − 4 × ожидаемая разница голов, вес половинится за 5 матчей), разница > VF_SHOTS;
  угловые: она подаёт больше, чем ждёт линия, в сравнении с соперником (вес половинится за 3 матча).
Все против — слабая, остальные — обычные.

Бэктест (project files backtest/higher_math/part5, пороги — медианы сезонов до 21/22):
победы: сильные ROI +6.2 / +17.7 / +14.1 / +21.1% (12–17, 17–22, 22 – янв. 2026, 2026), слабые −5.3 / −9.4 / −30.7 / −15.8%.

Фора (part7) — те же три признака за команду, на которую ставим: сильные ROI +6.8 / +6.1 / −5.6% (19–22,
22 – янв. 2026, 2026 — всего 54 ставки), слабые −3.5 / −1.1 / −4.0%. Проверка готового правила на 2005–2018 (part8):
+4.1 / +3.4% против −8.6 / −4.8%.

Тотал 2.5 (part4), обе команды вместе:
  деньги: в их последних матчах кэф на ТБ к началу игры падал (для ТМ — рос), вес половинится за 3 матча, > VF_OVER;
  удары:  забивали меньше, чем полагалось по ударам (для ТМ — больше), вес половинится за 6 матчей, < VF_LUCK.
Сильные ROI +8.8 / +3.2 / +15.9 / +13.5% (19–22, 22–24, 24 – янв. 2026, 2026), слабые −3.7 / +3.0 / −5.1 / −19.7%.

Данные — CSV football-data.co.uk (бесплатно, обновляются примерно дважды в неделю). Еврокубки и лиги,
которых там нет, не помечаются: на них правило не проверялось.
"""
import csv
import io
import json
import math
import os
from datetime import date, datetime, timedelta, timezone
from threading import Lock

from app.config import Config
from botcore import market
from botcore.common import DATA_DIR, logger

LEAGUES = ('E0', 'E1', 'E2', 'E3', 'EC', 'SC0', 'SC1', 'SC2', 'SC3', 'D1', 'D2', 'I1', 'I2', 'SP1', 'SP2',
           'F1', 'F2', 'N1', 'B1', 'P1', 'T1', 'G1')
URL = 'https://www.football-data.co.uk/mmz4281/{season}/{league}.csv'
FILE = 'value_filter.json'
SEASONS = 3                 # текущий и два прошлых: у более старых матчей вес уже близок к нулю
MIN_MATCHES = 5             # меньше матчей команды в базе — не помечаем
VF_LINE, VF_SHOTS = 0.007, 0.054
K_LINE, K_SHOTS = .5 ** (1 / 10), .5 ** (1 / 5)
SHOTS_PER_GOAL = 4
VF_OVER, VF_LUCK = 0.031, 0.068
K_OVER, K_LUCK = .5 ** (1 / 3), .5 ** (1 / 6)
# ожидаемые голы и удары матча по линии на тотал (регрессия на сезонах до 21/22): сдвиг, наклон
GOALS_FIT, SHOTS_FIT, LUCK_PER_SHOT = (.1362, .9417), (13.535, 3.6112), .1
CORNERS_FIT = (0.3028, 1.972)          # разность угловых хозяев по ожидаемой разнице голов
K_CORNERS = .5 ** (1 / 3)
RULE = 2                    # версия правила: метки прежней версии пересчитываются
VERSION = 3                 # формат строк файла: после смены база скачивается заново
WINS, TOTALS = ('П1', 'П2'), ('ТБ 2.5', 'ТМ 2.5')
HANDICAP_WIN = {'Ф1': 'П1', 'Ф2': 'П2'}       # фора судится по признакам победы той же команды
# стратегии «кэф выше честного»; движение линии, составы и пары выбирают ставку иначе
SOURCES = ('value', '70_percent', 'probable', 'late_value', 'tm25_premium', 'tm25_standard',
           'weak_win', 'strong_win', 'asian_ah', 'strong_ah')
CUPS = ('uefa', 'cup', 'copa', 'coppa', 'coupe', 'pokal', 'beker', 'taça', 'taca', 'trophy', 'friendl')
TAGS = ('strong', 'mixed', 'weak')
TAG_RU = {'strong': 'Сильные', 'mixed': 'Обычные', 'weak': 'Слабые'}
SIGNAL_RU = {'strong': '💪 Сильная ставка: все признаки за неё',
             'mixed': '▫️ Обычная ставка: признаки расходятся',
             'weak': '⚠️ Слабая ставка: все признаки против'}
MARKET_RU = {'win': 'Победа', 'ah': 'Фора', 'total': 'Тотал'}

_lock = Lock()
_path = None
_states = None              # {'E|Arsenal': {'league', 'hist': [(дата, линия, удары, матчей, линия на голы, везение, угловые)]}}
_teams = None


def set_path(p):
    """Тесты подставляют временный файл."""
    global _path, _states
    _path, _states = p, None


def _file():
    return _path or os.path.join(DATA_DIR, FILE)


def _country(league):
    return league[:2] if league[:2] in ('SC', 'SP') else league[0]


def _season_start(day):
    return day.year if day.month >= 7 else day.year - 1


def _season_code(y):
    return f'{y % 100:02d}{(y + 1) % 100:02d}'


# ------------------------------------------------------------
# CSV -> строки [дата, хозяева, гости, сдвиг линии, удары сверх ожидания, сдвиг ТБ, голы сверх ударов, угловые сверх ожидания]
# ------------------------------------------------------------
def _num(row, *cols):
    for c in cols:
        try:
            v = float(row.get(c) or '')
        except ValueError:
            continue
        if math.isfinite(v):
            return v
    return None


def _fair(row, *sets, top=1.3):
    """Первый полный и похожий на правду набор кэфов -> вероятности без маржи."""
    for cols in sets:
        o = [_num(row, c) for c in cols]
        if all(x and x > 1.005 for x in o) and .97 < sum(1 / x for x in o) < top:
            return market.devig(o)
    return None


def _pois(lam, n=16):
    p = [math.exp(-lam)]
    for i in range(1, n):
        p.append(p[-1] * lam / i)
    return p


def _bisect(f, lo, hi, n=22):
    for _ in range(n):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
    return (lo + hi) / 2


def exp_total(p_over):
    """Ожидаемая сумма голов: Пуассон с такой вероятностью ТБ 2.5."""
    return _bisect(lambda m: 1 - sum(_pois(m, 3)) - p_over, .8, 5.5)


def supremacy(p_home, p_away, p_over):
    """Ожидаемая разница голов: Пуассон, который даёт эти П1 − П2 и ТБ 2.5."""
    mu = exp_total(p_over)

    def diff(s):
        h, a = _pois(max((mu + s) / 2, .05)), _pois(max((mu - s) / 2, .05))
        ca = ch = d = 0.0
        for x, y in zip(h, a):
            d += x * ca - y * ch
            ca, ch = ca + y, ch + x
        return d - (p_home - p_away)
    return _bisect(diff, -4, 4)


def _day(s):
    for f in ('%d/%m/%Y', '%d/%m/%y'):
        try:
            return datetime.strptime(str(s).strip(), f).date()
        except ValueError:
            pass
    return None


def parse_csv(text):
    out = []
    for r in csv.DictReader(io.StringIO(text.lstrip('\ufeff').replace('ï»¿', ''))):
        day = _day(r.get('Date'))
        if not day or r.get('FTR') not in ('H', 'D', 'A'):
            continue
        op = _fair(r, ('PSH', 'PSD', 'PSA'), ('BFEH', 'BFED', 'BFEA'), ('AvgH', 'AvgD', 'AvgA'))
        cl = _fair(r, ('PSCH', 'PSCD', 'PSCA'), ('BFECH', 'BFECD', 'BFECA'), ('AvgCH', 'AvgCD', 'AvgCA'))
        if not op or not cl:
            continue
        ou = _fair(r, ('PC>2.5', 'PC<2.5'), ('AvgC>2.5', 'AvgC<2.5'), ('P>2.5', 'P<2.5'), ('Avg>2.5', 'Avg<2.5'))
        over = None                     # открытие и закрытие из одного источника: у биржи и Pinnacle свой уровень
        for o_, c_ in (('P', 'PC'), ('BFE', 'BFEC'), ('Avg', 'AvgC')):
            a, b = (_fair(r, (f'{x}>2.5', f'{x}<2.5'), top=1.15) for x in (o_, c_))
            if a and b:
                over = math.log(b[0] / b[1]) - math.log(a[0] / a[1])
                break
        line = math.log(cl[0] / cl[2]) - math.log(op[0] / op[2])
        hs, as_ = _num(r, 'HS'), _num(r, 'AS')
        hc, ac = _num(r, 'HC'), _num(r, 'AC')
        sup = supremacy(cl[0], cl[2], ou[0] if ou else .5)
        shots = None if hs is None or as_ is None else hs - as_ - SHOTS_PER_GOAL * sup
        corners = None if hc is None or ac is None else hc - ac - CORNERS_FIT[0] - CORNERS_FIT[1] * sup
        luck, goals = None, (_num(r, 'FTHG'), _num(r, 'FTAG'))
        if shots is not None and None not in goals and ou:
            mu = exp_total(ou[0])
            luck = sum(goals) - GOALS_FIT[0] - GOALS_FIT[1] * mu \
                - LUCK_PER_SHOT * (hs + as_ - SHOTS_FIT[0] - SHOTS_FIT[1] * mu)
        out.append([day.isoformat(), r['HomeTeam'].strip(), r['AwayTeam'].strip(), round(line, 4),
                    None if shots is None else round(shots, 2),
                    None if over is None else round(over, 4), None if luck is None else round(luck, 3),
                    None if corners is None else round(corners, 2)])
    return out


# ------------------------------------------------------------
# состояние команд
# ------------------------------------------------------------
def build_states(rows):
    """{'2627_E0': [строки]} -> {'E|Arsenal': {'league', 'hist': [(дата, линия, удары, матчей, линия на голы, везение, угловые), ...]}}"""
    flat = sorted((r + [key.split('_')[1]] for key, rs in rows.items() for r in rs), key=lambda r: r[0])
    st = {}
    for day, home, away, line, shots, over, luck, corners, lg in flat:
        for team, sg in ((home, 1), (away, -1)):
            s = st.setdefault(f'{_country(lg)}|{team}', {'league': lg, 'hist': []})
            _, l0, s0, n, o0, u0, c0 = s['hist'][-1] if s['hist'] else (None, 0.0, 0.0, 0, 0.0, 0.0, 0.0)
            s['league'] = lg
            s['hist'].append((day, K_LINE * l0 + (1 - K_LINE) * sg * line,
                              s0 if shots is None else K_SHOTS * s0 + (1 - K_SHOTS) * sg * shots, n + 1,
                              o0 if over is None else K_OVER * o0 + (1 - K_OVER) * over,
                              u0 if luck is None else K_LUCK * u0 + (1 - K_LUCK) * luck,
                              c0 if corners is None else K_CORNERS * c0 + (1 - K_CORNERS) * sg * corners))
    return st


def _load():
    try:
        with open(_file(), encoding='utf-8') as f:
            d = json.load(f)
        return d if d.get('v') == VERSION else {}
    except (FileNotFoundError, ValueError):
        return {}


def states():
    global _states
    with _lock:
        if _states is None:
            _states = build_states(_load().get('rows') or {})
        return _states


def _get(url):
    import requests
    r = requests.get(url, timeout=40)
    r.raise_for_status()
    return r.content.decode('latin-1')


def refresh(now=None, get=None):
    """Раз в день: текущий сезон заново, прошлые один раз. Сбой лиги оставляет её старые строки. -> число лиг."""
    global _states
    get = get or _get
    today = (now or datetime.now(timezone.utc)).date()
    cur = _season_start(today)
    old = _load().get('rows') or {}
    rows, done = {}, 0
    for y in range(cur - SEASONS + 1, cur + 1):
        for lg in LEAGUES:
            key = f'{_season_code(y)}_{lg}'
            # прошлый сезон перечитываем до конца августа: последние туры могли не успеть попасть в файл
            final = y < cur and not (y == cur - 1 and today < date(cur, 9, 1))
            if final and old.get(key):
                rows[key] = old[key]
                continue
            try:
                got = parse_csv(get(URL.format(season=_season_code(y), league=lg)))
            except Exception as e:
                logger.warning(f"value_filter {key}: {e}")
                got = []
            if len(got) >= len(old.get(key) or []):
                rows[key] = got
                done += bool(got)
            else:
                rows[key] = old[key]
    with _lock:
        tmp = _file() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'v': VERSION, 'at': today.isoformat(), 'rows': rows}, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, _file())
        _states = None
    return done


# ------------------------------------------------------------
# пометка
# ------------------------------------------------------------
def _norm(s):
    return ''.join(ch for ch in str(s or '').lower() if ch.isalnum())


def team_key(name):
    """Название API-Football -> ключ football-data. Список собран по совпадению дат и счетов матчей;
    новичок, которого в нём нет, остаётся без пометки."""
    global _teams
    if _teams is None:
        with open(os.path.join(os.path.dirname(__file__), 'value_filter_teams.json'), encoding='utf-8') as f:
            _teams = {_norm(k): v for k, v in json.load(f).items()}
    return _teams.get(_norm(name))


def market_of(selection):
    if selection in WINS:
        return 'win'
    if selection in TOTALS:
        return 'total'
    return 'ah' if str(selection or '').split(' ')[0] in HANDICAP_WIN else None


def assess(home, away, selection, day, league=''):
    """-> {'tag', 'line', 'shots', 'corners'} по матчам до day ('гггг-мм-дд') или None, если данных нет."""
    if market_of(selection) == 'ah':
        selection = HANDICAP_WIN[selection.split(' ')[0]]
    if selection not in WINS + TOTALS or any(w in str(league or '').lower() for w in CUPS):
        return None
    st = states()
    a, b = st.get(team_key(home)), st.get(team_key(away))
    if not a or not b or a['league'] != b['league']:      # разные дивизионы — кубок
        return None
    last = [next((x for x in reversed(t['hist']) if x[0] < day), None) for t in (a, b)]
    if not all(last) or min(x[3] for x in last) < MIN_MATCHES:
        return None
    fresh = (date.fromisoformat(day) - timedelta(days=120)).isoformat()
    if min(x[0] for x in last) < fresh:                   # база давно не обновлялась
        return None
    corners = None
    sg = 1 if selection in ('П1', 'ТБ 2.5') else -1
    if selection in WINS:
        line, shots = sg * (last[0][1] - last[1][1]), sg * (last[0][2] - last[1][2])
        corners = sg * (last[0][6] - last[1][6])
        votes = (line > VF_LINE, shots > VF_SHOTS, corners > 0)
    else:
        line, shots = sg * (last[0][4] + last[1][4]), sg * (last[0][5] + last[1][5])
        votes = (line > VF_OVER, shots < VF_LUCK)
    return {'tag': 'strong' if all(votes) else 'mixed' if any(votes) else 'weak', 'line': round(line, 4),
            'shots': round(shots, 2), 'corners': None if corners is None else round(corners, 2)}


def _base(source):
    s = str(source or '')
    return s[6:] if s.startswith('paper_') else s


def signal_line(match, now=None):
    """Строка для сигнала в Telegram или ''."""
    try:
        from botcore.clv_tracker import normalize_selection
        if not Config.VALUE_FILTER_ENABLED or _base(match.get('source')) not in SOURCES:
            return ''
        bb = match.get('best_bet') or {}
        r = assess(match.get('home'), match.get('away'), normalize_selection(bb.get('type'), bb.get('label')),
                   (now or datetime.now(timezone.utc)).date().isoformat(), match.get('league'))
        return SIGNAL_RU[r['tag']] if r else ''
    except Exception as e:
        logger.error(f"value_filter signal: {e}")
        return ''


def skip_weak(match):
    """Слабую победу рыночной стратегии не ставим: запись в paper_weak_win (одна на матч). -> True, если пропущена."""
    if not (Config.VALUE_FILTER_ENABLED and Config.WEAK_WIN_SKIP_ENABLED) or _base(match.get('source')) not in SOURCES:
        return False
    from botcore import clv_tracker, strategy_auto
    bb = match.get('best_bet') or {}
    sel = clv_tracker.normalize_selection(bb.get('type'), bb.get('label'))
    if sel not in WINS:
        return False
    r = assess(match.get('home'), match.get('away'), sel,
               datetime.now(timezone.utc).date().isoformat(), match.get('league'))
    if not r or r['tag'] != 'weak':
        return False
    if not strategy_auto.recorded(match.get('fixture_id'), 'weak_win'):
        clv_tracker.record_pick(match, source='paper_weak_win')
        logger.info(f"⚠️ Слабая победа пропущена: {match.get('home')} – {match.get('away')} {sel} @ {bb.get('odds')}")
    return True


def strong_pick(home, away, league, odds_data, day=None):
    """Сильная победа с кэфом мягкой конторы выше честной цены Pinnacle -> строка market.evaluate_selections или None."""
    day = day or datetime.now(timezone.utc).date().isoformat()
    for row in market.evaluate_selections(odds_data):
        if (row['label'] in WINS and Config.STRONG_WIN_MIN_EDGE < row['edge'] <= Config.MARKET_MAX_EDGE
                and market._is_sharp(row['prob_source']) and not market._is_sharp(row['bookmaker'])):
            r = assess(home, away, row['label'], day, league)
            if r and r['tag'] == 'strong':
                return row
    return None


def strong_ah_pick(home, away, league, odds_data, day=None):
    """Сильная фора на основной линии Pinnacle с кэфом конторы выше честного -> строка asian.evaluate или None."""
    from botcore import asian
    day = day or datetime.now(timezone.utc).date().isoformat()
    for row in asian.evaluate(odds_data, line_range=0):
        if row['kind'] == 'ah' and Config.STRONG_WIN_MIN_EDGE < row['edge'] * 100 <= Config.MARKET_MAX_EDGE:
            r = assess(home, away, row['label'], day, league)
            if r and r['tag'] == 'strong':
                return {'type': 'asian', 'label': row['label'], 'odds': row['odds'], 'bookmaker': row['bookmaker'],
                        'prob': round(row['prob'] * 100, 1)}
    return None


def record_strong(matches, get_odds=None, record=None, parse_time=None):
    """Бумага «Сильные победы» и «Сильные форы»: по одной ставке каждого вида на матч. -> число новых записей."""
    kinds = [(s, f) for s, f, on in (('strong_win', strong_pick, Config.STRONG_WIN_ENABLED),
                                     ('strong_ah', strong_ah_pick, Config.STRONG_AH_ENABLED)) if on]
    if not (Config.VALUE_FILTER_ENABLED and kinds):
        return 0
    from botcore import odds_age, strategy_auto
    if get_odds is None:
        from botcore.football_api import football_api
        get_odds = football_api.get_match_odds
    if parse_time is None:
        from botcore.common import parse_match_time_to_msk as parse_time
    record = record or strategy_auto.submit
    st, added = states(), 0
    for match in matches or []:
        fx, lg, teams = ((match or {}).get(k) or {} for k in ('fixture', 'league', 'teams'))
        home, away = ((teams.get(k) or {}).get('name', '') for k in ('home', 'away'))
        fid = fx.get('id')
        if (not fid or ((fx.get('status') or {}).get('short') or 'NS') not in ('NS', 'TBD')
                or not st.get(team_key(home)) or not st.get(team_key(away))):
            continue
        todo = [(s, f) for s, f in kinds if not strategy_auto.recorded(fid, s)]
        if not todo:
            continue
        try:
            fo = match.get('_preloaded_odds') or get_odds(fid)
            if not fo or odds_age.is_stale(fo):
                continue
            for source, pick in todo:
                row = pick(home, away, lg.get('name'), fo)
                if row and record({'fixture_id': fid, 'home': home, 'away': away, 'league': lg.get('name', ''),
                                   'league_id': lg.get('id'), 'match_time': parse_time(fx.get('date', ''))},
                                  source='paper_' + source, best_bet=row):
                    added += 1
        except Exception as e:
            logger.error(f"[strong] {fid}: {e}")
    logger.info(f"📝 Сильные победы и форы (бумага): новых записей {added}")
    return added


def tag_picks():
    """Помечает записи CLV-трекера без пометки или с пометкой по старому правилу по данным на день ставки. -> сколько помечено."""
    if not Config.VALUE_FILTER_ENABLED:
        return 0
    from botcore import clv_tracker as ct
    src = SOURCES + tuple('paper_' + s for s in SOURCES)
    with ct._conn() as c:
        rows = c.execute("SELECT id, home, away, league, selection, created_at FROM clv_picks"
                         f" WHERE (strength IS NULL OR COALESCE(strength_rule, 1) < {RULE})"
                         f" AND (selection IN ({','.join('?' * len(WINS + TOTALS))}) OR selection LIKE 'Ф1 %' OR selection LIKE 'Ф2 %')"
                         f" AND source IN ({','.join('?' * len(src))})", WINS + TOTALS + src).fetchall()
    n = 0
    for r in rows:
        a = assess(r['home'], r['away'], r['selection'], r['created_at'][:10], r['league'])
        if a:
            with ct._lock, ct._conn() as c:
                c.execute("UPDATE clv_picks SET strength=?, strength_line=?, strength_shots=?, strength_corners=?,"
                          " strength_rule=? WHERE id=?", (a['tag'], a['line'], a['shots'], a['corners'], RULE, r['id']))
            n += 1
    return n


def daily_job():
    if Config.VALUE_FILTER_ENABLED:
        done = refresh()
        logger.info(f"💪 Сильные/слабые ставки: обновлено лиг {done}, помечено {tag_picks()}")


def boot_job():
    """После деплоя: скачать базу, если её ещё нет, и пометить прошлые ставки."""
    if Config.VALUE_FILTER_ENABLED and not _load().get('rows'):
        daily_job()


# ------------------------------------------------------------
# счёт
# ------------------------------------------------------------
def groups(now=None):
    """[(рынок, 'real'|'paper', пометка, строки)] без пустых: матч+исход один раз, реальная запись важнее бумаги."""
    from botcore import clv_tracker as ct
    with ct._conn() as c:
        rows = c.execute("SELECT * FROM clv_picks WHERE strength IS NOT NULL AND kickoff_utc <= ? ORDER BY id",
                         (ct._iso(now or ct._utcnow()),)).fetchall()
    out = {(m, g, t): [] for m in MARKET_RU for g in ('real', 'paper') for t in TAGS}
    seen = set()
    for paper in (False, True):
        for r in rows:
            k = (r['fixture_id'], r['selection'])
            if r['source'].startswith('paper_') == paper and k not in seen:
                seen.add(k)
                out[market_of(r['selection']), 'paper' if paper else 'real', r['strength']].append(r)
    return [(*k, v) for k, v in out.items() if v]


def _name(market_, group, tag):
    return f"{MARKET_RU[market_]}: {TAG_RU[tag].lower()}" + (', бумага' if group == 'paper' else '')


def summary(now=None):
    """Для приложения: [{'market', 'group', 'tag', 'name', 'n', 'n_clv', 'avg_clv', 'roi', 'settled'}]"""
    from botcore import clv_tracker as ct
    out = []
    for m, g, t, rows in groups(now):
        s = ct._summary(rows)
        out.append({'market': m, 'group': g, 'tag': t, 'name': _name(m, g, t),
                    'n': s['n'], 'n_clv': s['n_clv'], 'settled': s['n_settled'],
                    'avg_clv': None if s['avg_clv'] is None else round(s['avg_clv'], 2),
                    'roi': None if s['roi'] is None else round(s['roi'], 1)})
    return out


def report_lines(now=None):
    from botcore import clv_tracker as ct
    return [ct._line(_name(m, g, t), ct._summary(rows)) for m, g, t, rows in groups(now)]
