# -*- coding: utf-8 -*-
"""
Инструменты приложения Quantum Tracker (вкладка «Инструменты» и связанные карточки).

1. Проверка кэфа: пользователь вводит кэф своей конторы на исход матча, бот сравнивает его
   со справедливой вероятностью рынка (Pinnacle без маржи, иначе консенсус, см. market.py)
   и говорит, есть ли перевес.
2. Банкролл: размер ставки по дробному Келли от банка пользователя.
3. CLV по неделям и стратегиям (из clv_tracker.db).
4. Разборы Claude и еженедельные отчёты: архив текстов, которые бот отправил админу.
5. Лайв-сигнал 85': фаворит не ведёт к 85-й минуте (данные late85.json) + порог кэфа.
"""
import json
import os
import time
from datetime import datetime, timedelta
from threading import Lock

from app.config import Config
from botcore import market
from botcore.common import DATA_DIR, logger

# ------------------------------------------------------------
# банкролл / Келли
# ------------------------------------------------------------
BANKROLL_DEFAULTS = {'kelly_fraction': 0.25, 'max_pct': 5.0, 'min_edge': 2.0}
_lock = Lock()
_paths = {}


def set_path(name, path):
    """Тесты подставляют временные файлы."""
    _paths[name] = path


def _file(name):
    return _paths.get(name) or os.path.join(DATA_DIR, name)


def _read_json(name, default):
    try:
        with open(_file(name), 'r', encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return default


def _write_json(name, data):
    with _lock:
        tmp = _file(name) + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, _file(name))


def _bank():
    try:
        from app.database.storage import storage
        return float(storage.load_bank())
    except Exception:
        return 1000.0


def get_bankroll():
    s = dict(BANKROLL_DEFAULTS)
    s.update({k: v for k, v in (_read_json('bankroll.json', {}) or {}).items() if k in BANKROLL_DEFAULTS})
    s['bank'] = _bank()
    return s


def save_bankroll(data):
    """Сохраняет параметры Келли (и банк, если передан). Значения зажимаются в разумные рамки."""
    cur = get_bankroll()
    out = {}
    try:
        out['kelly_fraction'] = min(max(float(data.get('kelly_fraction', cur['kelly_fraction'])), 0.05), 1.0)
        out['max_pct'] = min(max(float(data.get('max_pct', cur['max_pct'])), 0.5), 25.0)
        out['min_edge'] = min(max(float(data.get('min_edge', cur['min_edge'])), 0.0), 20.0)
    except (TypeError, ValueError):
        raise ValueError('параметры должны быть числами')
    _write_json('bankroll.json', out)
    if data.get('bank') not in (None, ''):
        bank = float(data['bank'])
        if bank <= 0:
            raise ValueError('банк должен быть больше 0')
        from app.database.storage import storage
        storage.save_bank(bank)
    return get_bankroll()


def kelly_stake(p, odds, bank, fraction=0.25, max_pct=5.0):
    """Ставка по дробному Келли: bank × fraction × (p·o − 1)/(o − 1), не больше max_pct% банка.
    p — вероятность (0..1). Без перевеса -> 0."""
    try:
        p, odds, bank = float(p), float(odds), float(bank)
    except (TypeError, ValueError):
        return 0.0
    if not (0 < p < 1) or odds <= 1.0 or bank <= 0:
        return 0.0
    f = (p * odds - 1) / (odds - 1)
    if f <= 0:
        return 0.0
    stake = bank * f * fraction
    return round(min(stake, bank * max_pct / 100.0), 2)


# ------------------------------------------------------------
# проверка кэфа
# ------------------------------------------------------------
_ODDS_CACHE = {}
_ODDS_TTL = 300           # линия матча кэшируется на 5 минут (экономим лимит API)


def _fixture_odds(fid, fetch=None):
    now = time.time()
    hit = _ODDS_CACHE.get(fid)
    if hit and now - hit[0] < _ODDS_TTL:
        return hit[1]
    if fetch is None:
        from botcore.clv_tracker import fetch_fixture_odds as fetch
    data = fetch(fid)
    _ODDS_CACHE[fid] = (now, data)
    return data


def _verdict(edge_pct, min_edge):
    if edge_pct >= min_edge:
        return 'bet', f'Ставить: перевес {edge_pct:+.1f}% над честной ценой'
    if edge_pct >= 0:
        return 'thin', f'Перевес слишком мал ({edge_pct:+.1f}%), лучше пропустить'
    return 'no', f'Не ставить: кэф ниже честного ({edge_pct:+.1f}%)'


def odds_check(fixture_id, selection, odds, fetch=None, settings=None):
    """-> dict с честной вероятностью/кэфом, перевесом и ставкой по Келли, или {'error': ...}."""
    if selection not in market.ALL_SELECTIONS:
        return {'error': f'неизвестный исход {selection}; есть: {", ".join(market.ALL_SELECTIONS)}'}
    try:
        odds = float(str(odds).replace(',', '.'))
    except (TypeError, ValueError):
        return {'error': 'кэф должен быть числом'}
    if odds <= 1.0 or odds > 1000:
        return {'error': 'кэф должен быть больше 1'}
    data = _fixture_odds(int(fixture_id), fetch)
    if not data:
        return {'error': 'у матча пока нет линии у букмекеров'}
    mkt, parts, price_key = market.ALL_SELECTIONS[selection]
    fair = market.fair_probabilities(data, markets={**market.MARKETS, **market.EXTRA_MARKETS}).get(mkt)
    if not fair:
        return {'error': 'недостаточно букмекеров для честной цены на этот рынок'}
    p = sum(fair['probs'][k] for k in parts)
    edge = (p * odds - 1) * 100
    s = settings or get_bankroll()
    code, text = _verdict(edge, float(s.get('min_edge', 2.0)))
    if edge > market.MAX_EDGE * 100:
        text += '. Перевес необычно большой: проверьте кэф и исход'
    best_odds, best_bm = market.best_price(data, price_key)
    stake = kelly_stake(p, odds, s['bank'], s['kelly_fraction'], s['max_pct']) if code == 'bet' else 0.0
    return {
        'selection': selection, 'odds': odds,
        'prob': round(p * 100, 1), 'fair_odds': round(1 / p, 3) if p > 0 else None,
        'source': fair['source'], 'edge': round(edge, 2),
        'verdict': code, 'text': text,
        'best_odds': best_odds or None, 'best_bookmaker': best_bm,
        'stake': stake, 'bank': s['bank'], 'kelly_fraction': s['kelly_fraction'],
    }


def probable_for_fixture(fixture_id, fetch=None):
    """Блок «Вероятные исходы» для матча (та же логика, что у стратегии probable)."""
    from app.config import Config
    from botcore import probable
    data = _fixture_odds(int(fixture_id), fetch)
    if not data:
        return {'error': 'у матча пока нет линии у букмекеров'}
    res = probable.probable_outcomes(
        data, top_n=int(getattr(Config, 'PROBABLE_TOP_N', 5)),
        min_prob=float(getattr(Config, 'PROBABLE_MIN_PROB', 60)) / 100,
        min_edge=float(getattr(Config, 'MARKET_MIN_EDGE', 2.0)) / 100,
        max_edge=float(getattr(Config, 'MARKET_MAX_EDGE', 15.0)) / 100)
    if not res['outcomes']:
        return {'error': 'недостаточно букмекеров для честной цены'}
    return {'outcomes': res['outcomes'], 'best': res['best'],
            'min_prob': float(getattr(Config, 'PROBABLE_MIN_PROB', 60))}


def upcoming_fixtures(get_matches=None, now=None, league_ids=None):
    """Не начавшиеся матчи лиг бота на сегодня и завтра (МСК) для выбора в проверке кэфа."""
    from botcore.common import TIMEZONE_OFFSET
    learn_logos = get_matches is None          # эмблемы запоминаем только с настоящих ответов API
    if get_matches is None:
        from botcore.football_api import football_api
        get_matches = football_api.get_matches
    if league_ids is None:
        from botcore.lm_helpers import _app_league_ids
        league_ids = _app_league_ids()
    now = now or datetime.utcnow()
    msk = now + timedelta(hours=TIMEZONE_OFFSET)
    dates = [(msk + timedelta(days=i)).strftime('%Y-%m-%d') for i in (0, 1)]
    out, seen = [], set()
    now_ts = now.timestamp() if now.tzinfo else (now - datetime(1970, 1, 1)).total_seconds()
    for lid in league_ids:
        for d in dates:
            try:
                fixtures = get_matches(lid, d) or []
            except Exception as e:
                logger.warning(f"upcoming {lid} {d}: {e}")
                continue
            if learn_logos:
                from botcore import team_logos
                team_logos.safe_remember(fixtures, league_ids)
            for f in fixtures:
                fx = f.get('fixture') or {}
                fid = fx.get('id')
                ts = fx.get('timestamp') or 0
                if not fid or fid in seen or ts <= now_ts:
                    continue
                if (fx.get('status') or {}).get('short') not in ('NS', 'TBD'):
                    continue
                seen.add(fid)
                t = f.get('teams') or {}
                lg = f.get('league') or {}
                out.append({
                    'fixture_id': fid, 'ts': ts,
                    'time': (datetime(1970, 1, 1) + timedelta(seconds=ts + TIMEZONE_OFFSET * 3600)).strftime('%d.%m %H:%M'),
                    'home': (t.get('home') or {}).get('name', ''), 'away': (t.get('away') or {}).get('name', ''),
                    'league': lg.get('name', ''), 'league_id': lg.get('id'),
                })
    out.sort(key=lambda x: x['ts'])
    return out


# ------------------------------------------------------------
# CLV по неделям
# ------------------------------------------------------------
SOURCE_NAMES = {'line_movement': 'Line Movement', '70_percent': 'Топ (70%+)', 'value': 'Value',
                'tm25_premium': 'ТМ 2.5', 'tm25_standard': 'ТМ 2.5', 'x2': 'X2',
                'probable': 'Вероятные исходы',
                'paper_nl_draw': 'Бумага: ничья Эредивизи', 'paper_pt_home': 'Бумага: гранды Португалии дома',
                'paper_lineup': 'Бумага: составы', 'paper_lineup_inv': 'Бумага: составы (инверсия)',
                'paper_dc_pair': 'Бумага: пары двойного шанса', 'paper_late_value': 'Бумага: поздний скан',
                'fav_over': 'Фаворит и ТБ растут вместе', 'paper_fav_over': 'Бумага: фаворит и ТБ растут',
                'paper_strong_win': 'Бумага: сильные победы',
                'paper_strong_ah': 'Бумага: сильные форы',
                'paper_weak_win': 'Бумага: слабые победы (пропущены)',
                'exp_dz2': 'Эксперимент: 2-я лига Алжира', 'paper_exp_dz2': 'Бумага: 2-я лига Алжира',
                'exp_new': 'Эксперимент: новые лиги', 'paper_exp_new': 'Бумага: новые лиги'}


def _week(s):
    try:
        d = datetime.strptime(str(s)[:10], '%Y-%m-%d')
    except ValueError:
        return None
    return (d - timedelta(days=d.weekday())).strftime('%Y-%m-%d')   # понедельник недели


def _agg(rows):
    clvs = [r['clv'] for r in rows if r['clv'] is not None]
    settled = [r for r in rows if r['result'] in ('win', 'loss', 'push')]
    profit = sum(r['profit'] or 0 for r in settled)
    return {
        'n': len(rows), 'n_clv': len(clvs),
        'avg_clv': round(sum(clvs) / len(clvs), 2) if clvs else None,
        'beat': round(sum(1 for c in clvs if c > 0) / len(clvs) * 100, 1) if clvs else None,
        'settled': len(settled), 'roi': round(profit / len(settled) * 100, 1) if settled else None,
    }


def clv_weekly(weeks=12, now=None):
    """{'weeks': [...понедельники], 'total': {...}, 'by_week': {wk: agg}, 'by_strategy': {name: {...,'weeks': {wk: avg_clv}}}}"""
    from botcore import clv_tracker, strategy_auto
    now = now or datetime.utcnow()
    since = (now - timedelta(weeks=weeks)).strftime('%Y-%m-%d')
    try:
        with clv_tracker._conn() as c:
            rows = [dict(r) for r in c.execute(
                "SELECT created_at, source, clv, result, profit FROM clv_picks WHERE created_at >= ?", (since,))]
    except Exception as e:
        logger.error(f"clv_weekly: {e}")
        rows = []
    for r in rows:
        r['week'] = _week(r['created_at'])
        r['strategy'] = SOURCE_NAMES.get(r['source']) or strategy_auto.source_name(r['source'])
    wk_list = sorted({r['week'] for r in rows if r['week']})
    real = [r for r in rows if not str(r['source'] or '').startswith('paper_')]   # бумага не в итогах
    by_week = {w: _agg([r for r in real if r['week'] == w]) for w in wk_list}
    by_strategy = {}
    for name in sorted({r['strategy'] for r in rows}):
        sub = [r for r in rows if r['strategy'] == name]
        a = _agg(sub)
        a['weeks'] = {w: _agg([r for r in sub if r['week'] == w])['avg_clv'] for w in wk_list}
        by_strategy[name] = a
    try:
        from botcore import value_filter
        strength = value_filter.summary()
    except Exception as e:
        logger.error(f"value_filter summary: {e}")
        strength = []
    return {'weeks': wk_list, 'total': _agg(real), 'by_week': by_week, 'by_strategy': by_strategy,
            'strength': strength}


# ------------------------------------------------------------
# разборы Claude и отчёты
# ------------------------------------------------------------
REVIEWS_FILE = 'claude_reviews.jsonl'
REVIEWS_KEEP = 500


def add_review(text, kind='claude', title=''):
    """Сохраняет текст разбора/отчёта для вкладки «Разборы». Ошибки не пробрасываются."""
    try:
        text = str(text or '').strip()
        if not text:
            return False
        rec = {'ts': (datetime.utcnow() + timedelta(hours=3)).strftime('%Y-%m-%d %H:%M'), 'kind': kind,
               'title': str(title or '')[:200], 'text': text[:20000]}
        with _lock:
            path = _file(REVIEWS_FILE)
            lines = []
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as fh:
                    lines = fh.readlines()[-(REVIEWS_KEEP - 1):]
            lines.append(json.dumps(rec, ensure_ascii=False) + '\n')
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as fh:
                fh.writelines(lines)
            os.replace(tmp, path)
        return True
    except Exception as e:
        logger.error(f"add_review: {e}")
        return False


def list_reviews(limit=50, kind=None):
    out = []
    try:
        with open(_file(REVIEWS_FILE), 'r', encoding='utf-8') as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if kind and r.get('kind') != kind:
                    continue
                out.append(r)
    except FileNotFoundError:
        return []
    return list(reversed(out))[:limit]


# ------------------------------------------------------------
# лайв-сигнал 85'
# ------------------------------------------------------------
def late85_odds_min():
    return float(getattr(Config, 'LATE85_ODDS_MIN', 2.4))


def late85_signal_text(rec):
    a = rec.get('at85') or {}
    over = a.get('over')
    thr = late85_odds_min()
    side = 'хозяева' if rec.get('fav') == 'home' else 'гости'
    state = {'level': 'ничья', 'trails': 'проигрывает'}.get(rec.get('fav_state'), '')
    score = a.get('score') or ['?', '?']
    head = '🔥 СИГНАЛ 85\'' if over and over >= thr else '⏱ 85\': фаворит не ведёт'
    price = (f"ТБ {a.get('line')} @ {over:.2f} " + ('≥' if over >= thr else '<') + f" порога {thr:.2f}") \
        if over else f"ТБ {a.get('line')}: лайв-кэфа нет"
    return (f"{head}\n{rec.get('home')} – {rec.get('away')} {score[0]}:{score[1]} ({a.get('min')}')\n"
            f"Фаворит ({side}) {state}. {price}\n"
            f"Бумажный трекинг: бэктест даёт гол после 85' в 42–50% (честный кэф 2.0–2.4).")


def late85_signals(days=2, now=None):
    """Сигнальные матчи late85 за последние дни, новые сверху."""
    from botcore import late85
    now = now or datetime.utcnow()
    since = (now - timedelta(days=days)).strftime('%Y-%m-%d')
    thr = late85_odds_min()
    out = []
    for fid, r in (late85._load() or {}).items():
        if not r.get('signal') or r.get('date', '') < since or not r.get('at85'):
            continue
        a = r['at85']
        ft = r.get('ft')
        goal = None
        if isinstance(ft, list):
            goal = sum(ft) > sum(a.get('score') or [0, 0])
        out.append({
            'fixture_id': fid, 'date': r.get('date'), 'home': r.get('home'), 'away': r.get('away'),
            'minute': a.get('min'), 'score': a.get('score'), 'line': a.get('line'),
            'over': a.get('over'), 'value': bool(a.get('over') and a['over'] >= thr),
            'fav': r.get('fav'), 'fav_state': r.get('fav_state'),
            'pre': r.get('pre'), 'ft': ft, 'late_goal': goal, 'at': r.get('at85_at') or r.get('seen'),
        })
    out.sort(key=lambda x: (x['date'] or '', x['at'] or ''), reverse=True)
    return {'threshold': thr, 'signals': out}


def notify_admin_plain(text, post=None):
    """Короткое уведомление в личный чат админа (без канала и без заголовка «разбор»)."""
    token = getattr(Config, 'TELEGRAM_TOKEN', '')
    chat_id = getattr(Config, 'ADMIN_CHAT_ID', '')
    if not token or not chat_id:
        return False
    if post is None:
        import requests
        post = requests.post
    try:
        r = post(f"https://api.telegram.org/bot{token}/sendMessage",
                 json={'chat_id': chat_id, 'text': text, 'disable_web_page_preview': True}, timeout=10)
        return getattr(r, 'status_code', 0) == 200
    except Exception as e:
        logger.warning(f"notify_admin_plain: {e}")
        return False
