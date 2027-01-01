# -*- coding: utf-8 -*-
"""
Автопереключение стратегий: бот сам решает, какие ставить, какие вести на бумаге, какие выключить.

Режимы стратегии:
  real  — сигнал в Telegram + история + автоставки (виртуальный банк) + CLV-учёт;
          для лайва и карточек, у которых нет расчёта в истории, — пуш админу;
  paper — только запись (CLV-трекер или свой журнал), без сигналов;
  off   — ничего не записывается.

Раз в неделю (понедельник, 10:15 МСК, после CLV-отчёта) каждая стратегия проверяется на ставках,
сделанных С МОМЕНТА ПОСЛЕДНЕГО ПЕРЕКЛЮЧЕНИЯ:
  paper -> real:  матчей ≥ target (обычно 50), средний CLV ≥ +1%, t ≥ 2.5 и ROI не противоречит (t > −2);
  real  -> paper: матчей ≥ 30, средний CLV < 0, t ≤ −2.5;
  paper -> off:   матчей ≥ target, средний CLV < 0, t ≤ −2.5.
У лайв-стратегий закрывающей линии нет, поэтому вместо CLV — ROI (выборка от 100 ставок, для «Камбэка» 50, для 71–85' 150).
Так же по ROI (от 300 ставок) оценивается fav_over: она ставит по самой закрывающей линии.

Почему t = 2.5, а не «CLV > 0»: проверка повторяется каждую неделю, и при t ≥ 2 стратегия без перевеса
за 30 недель «проходит» случайно в 4–8% случаев, при 2.5 — в 2–3%. Настоящий перевес +2% проходит почти всегда
за 50–60 матчей (симуляция на разбросе CLV бота, 4–6 п.п.).

t считается по матчам, а не по ставкам: две ставки на один матч — одно независимое наблюдение.
CLV берётся только к закрытию Pinnacle (консенсус мягких контор — не эталон).

Состояние — strategy_state.json на диске Render, а не env. Режим, поставленный руками в приложении,
автомат не трогает, пока его не вернут («Вернуть автомат»).

Источник в CLV-трекере показывает режим: в реальном режиме 'asian_ah', на бумаге 'paper_asian_ah'.
Поэтому все старые отчёты, которые отделяют бумагу по префиксу paper_, работают без изменений.
"""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from threading import RLock

from botcore.common import DATA_DIR, logger

FILE = 'strategy_state.json'
MODES = ('real', 'paper', 'off')
MODE_RU = {'real': 'реальные ставки', 'paper': 'бумага', 'off': 'выключена'}

T_UP = 2.5            # значимость для включения
T_DOWN = -2.5         # значимость для отключения
MIN_CLV_UP = 1.0      # %, средний CLV для включения
MIN_ROI_UP = 3.0      # %, средний ROI для включения (лайв, где CLV нет)
ROI_VETO_T = -2.0     # включение блокируется, если ROI при этом значимо отрицательный
N_DOWN_REAL = 30      # матчей, после которых реальную стратегию уже можно отключить
LOG_KEEP = 200

# key -> name, mode (по умолчанию), target, metric, sources (имена в CLV-трекере без paper_) или journal
STRATEGIES = {
    'line_movement': {'name': 'Line Movement', 'mode': 'real', 'sources': ('line_movement',)},
    'top': {'name': 'Топ (70%+)', 'mode': 'real', 'sources': ('70_percent',)},
    'value': {'name': 'Value', 'mode': 'real', 'sources': ('value',)},
    'tm25': {'name': 'ТМ 2.5', 'mode': 'real', 'sources': ('tm25_premium', 'tm25_standard')},
    'probable': {'name': 'Вероятные исходы', 'mode': 'real', 'sources': ('probable',)},
    'late_value': {'name': 'Поздний скан (за 3 ч)', 'sources': ('late_value',)},
    'fav_over': {'name': 'Фаворит и ТБ растут вместе', 'sources': ('fav_over',), 'metric': 'roi', 'target': 300},
    'asian_ah': {'name': 'Азиатская фора', 'sources': ('asian_ah',)},
    'asian_tot': {'name': 'Азиатские тоталы', 'sources': ('asian_tot',)},
    'nl_draw': {'name': 'Ничья Эредивизи', 'sources': ('nl_draw',)},
    'pt_home': {'name': 'Гранды Португалии дома', 'sources': ('pt_home',), 'target': 30},
    'lineup': {'name': 'Составы: против ротации', 'sources': ('lineup',)},
    'lineup_inv': {'name': 'Составы: инверсия', 'sources': ('lineup_inv',)},
    'dc_pair': {'name': 'Пары двойного шанса', 'sources': ('dc_pair',)},
    'cards': {'name': 'Карточки', 'journal': 'cards', 'target': 200},
    'cards_inv': {'name': 'Карточки, инверсия', 'journal': 'cards', 'target': 200},
    'live_probable': {'name': 'Вероятные исходы в лайве', 'journal': 'live', 'metric': 'roi', 'target': 100},
    'live71': {'name': "Лайв, ставки на 71–85'", 'journal': 'live71', 'metric': 'roi', 'target': 150},
    'live71_exp': {'name': "Лайв, ставки на 71–85', другие лиги", 'journal': 'live71', 'metric': 'roi',
                   'target': 150},
    'ht2': {'name': 'Камбэк фаворита (перерыв)', 'journal': 'ht2', 'metric': 'roi', 'target': 50},
    'var_over': {'name': 'Отмена гола → ТБ 1-го тайма', 'journal': 'var', 'metric': 'roi', 'target': 100},
    'var_under': {'name': 'Отмена гола → ТМ 1-го тайма', 'journal': 'var', 'metric': 'roi', 'target': 100},
    'exp_dz2': {'name': 'Эксперимент: 2-я лига Алжира', 'sources': ('exp_dz2',)},
    'exp_dz2_live': {'name': 'Эксперимент: 2-я лига Алжира, лайв', 'journal': 'live_exp', 'metric': 'roi',
                     'target': 100},
    'exp_new': {'name': 'Эксперимент: новые лиги', 'sources': ('exp_new',)},
    'exp_new_live': {'name': 'Эксперимент: новые лиги, лайв', 'journal': 'live_exp', 'metric': 'roi',
                     'target': 100},
    'late85': {'name': "Поздний гол 85'+", 'journal': 'late85', 'metric': 'roi', 'target': 100, 'mode': 'real'},
}
# пишутся только на бумагу, автоматом не включаются (botcore/value_filter.py)
PAPER_ONLY = {'strong_win': 'сильные победы', 'strong_ah': 'сильные форы',
              'weak_win': 'слабые победы (пропущены)'}
_BY_SOURCE = {s: k for k, m in STRATEGIES.items() for s in m.get('sources', ())}

_lock = RLock()
_path = None


def set_path(p):
    """Тесты подставляют временный файл."""
    global _path
    _path = p


def _file():
    return _path or os.path.join(DATA_DIR, FILE)


def _utcnow():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


# ------------------------------------------------------------
# состояние
# ------------------------------------------------------------
def _load():
    """Нет файла — состояние по умолчанию. Битый файл — исключение: молча вернуть
    отключённые стратегии в реальные ставки нельзя."""
    try:
        with open(_file(), encoding='utf-8') as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {}
    if not isinstance(d, dict):
        raise ValueError(f'{FILE}: ожидался объект')
    d.setdefault('auto', True)
    d.setdefault('strategies', {})
    d.setdefault('log', [])
    return d


def _save(d):
    d['log'] = d['log'][-LOG_KEEP:]
    tmp = _file() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _file())


def _default(key):
    return STRATEGIES[key].get('mode', 'paper')


def _rec(state, key):
    r = state['strategies'].get(key) or {}
    return {'mode': r.get('mode') if r.get('mode') in MODES else _default(key),
            'since': r.get('since'), 'manual': bool(r.get('manual'))}


def base_source(source):
    s = str(source or '')
    return s[len('paper_'):] if s.startswith('paper_') else s


def mode(key):
    """Режим стратегии. Если файл состояния не читается, ничего не ставим: 'paper'."""
    try:
        with _lock:
            return _rec(_load(), key)['mode']
    except Exception as e:
        logger.error(f"strategy_auto: состояние не читается ({e}), режим {key} = paper")
        return 'paper'


def mode_of_source(source):
    """Режим по имени источника ('value', 'paper_asian_ah', ...). Незнакомый источник: как раньше."""
    key = _BY_SOURCE.get(base_source(source))
    if key is None:
        return 'paper' if str(source or '').startswith('paper_') else 'real'
    return mode(key)


def source_name(source):
    """Подпись источника для отчётов: 'paper_value' -> 'Бумага: Value'."""
    key = _BY_SOURCE.get(base_source(source))
    if key is None:
        extra = PAPER_ONLY.get(base_source(source))
        return f'Бумага: {extra}' if extra else str(source or '—')
    name = STRATEGIES[key]['name']
    if not str(source).startswith('paper_'):
        return name
    return 'Бумага: ' + (name if name[0].isascii() else name[0].lower() + name[1:])


# ------------------------------------------------------------
# запись ставки в нужном режиме
# ------------------------------------------------------------
def split_picks(picks):
    """Кандидаты реальных стратегий -> те, что можно ставить. Переведённые на бумагу
    записываются в CLV-трекер как paper_*, выключенные отбрасываются."""
    from botcore import clv_tracker, value_filter
    out = []
    for p in picks or []:
        src = p.get('source') or 'line_movement'
        m = mode_of_source(src)
        if m == 'real':
            if not _weak(value_filter, p):
                out.append(p)
        elif m == 'paper' and not recorded(p.get('fixture_id'), src):     # одна запись на матч
            clv_tracker.record_pick(p, source='paper_' + base_source(src))
    return out


def _weak(value_filter, pick):
    """Слабая победа: пропустить. Сбой проверки ставку не отменяет."""
    try:
        return value_filter.skip_weak(pick)
    except Exception as e:
        logger.error(f"value_filter skip_weak: {e}")
        return False


def submit(match, source=None, best_bet=None):
    """Ставка бумажного источника (paper.py, asian.py, line_watch, lineups, пары ДШ).
    paper -> запись paper_*; real -> запись без префикса и сигнал; off -> ничего.
    Одна ставка на матч: если у бота на матч уже есть сигнал, вторая уходит в бумагу.
    -> True, если записана новая."""
    from botcore import clv_tracker
    base = base_source(source)
    m = mode_of_source(source)
    if m == 'off':
        return False
    if m == 'paper':
        return clv_tracker.record_pick(match, source='paper_' + base, best_bet=best_bet)
    from botcore import lm_helpers, value_filter
    if recorded(match.get('fixture_id'), base, best_bet):
        return False
    md = _signal(match, base, best_bet)
    if _weak(value_filter, md):
        return False
    if lm_helpers.has_signal(md):
        return clv_tracker.record_pick(match, source='paper_' + base, best_bet=best_bet)
    if not clv_tracker.record_pick(match, source=base, best_bet=best_bet):
        return False
    lm_helpers.publish_signal(md)
    return True


def recorded(fixture_id, source, best_bet=None):
    """У стратегии уже есть запись на матч (в любом режиме); с best_bet — именно на этот исход."""
    from botcore import clv_tracker
    base = base_source(source)
    q = "SELECT 1 FROM clv_picks WHERE fixture_id=? AND source IN (?,?)"
    args = [int(fixture_id or 0), base, 'paper_' + base]
    if best_bet:
        q += " AND selection=?"
        args.append(clv_tracker.normalize_selection(best_bet.get('type'), best_bet.get('label')))
    try:
        with clv_tracker._conn() as c:
            return c.execute(q + " LIMIT 1", args).fetchone() is not None
    except Exception as e:
        logger.error(f"strategy_auto recorded: {e}")
        return False


def _signal(match, base, best_bet):
    """Запись бумажного источника -> сигнал в формате стратегий бота."""
    from botcore.analysis import calculate_stake
    from app.database.storage import storage
    bb = dict(best_bet or {})
    odds, prob = float(bb.get('odds') or 0), float(bb.get('prob') or 0)
    bb['ev'] = round((prob / 100 * odds - 1) * 100, 1) if prob else 0
    bb.setdefault('fair_odds', round(100 / prob, 3) if prob else None)
    bb.update(odds_updated=True, market_anchored=bool(prob))
    try:
        bb['stake'] = calculate_stake(bank=storage.load_bank(), prob_pct=prob, odds=odds)
    except Exception:
        bb['stake'] = 0
    return {**match, 'source': base, 'best_bet': bb, 'bets': [bb], 'auto_promoted': True, 'weather_reason': ''}


def push(key, text):
    """Пуш админу от журнальной стратегии (лайв, карточки), если она в реальном режиме."""
    if mode(key) != 'real':
        return False
    from botcore import app_tools
    return app_tools.notify_admin_plain(f"🤖 {STRATEGIES[key]['name']}\n{text}")


# ------------------------------------------------------------
# выборка: [{'fid', 'clv' (%) или None, 'profit' (ед.) или None}]
# ------------------------------------------------------------
def _ts_iso(ts):
    return _iso(datetime.fromtimestamp(ts, timezone.utc))


def _won(result):
    return {'won': True, 'win': True, 'lost': False, 'loss': False}.get(result)


def _tracker_rows(key, since):
    from botcore import clv_tracker, market
    names = [x for s in STRATEGIES[key]['sources'] for x in (s, 'paper_' + s)]
    with clv_tracker._conn() as c:
        rows = c.execute("SELECT fixture_id, clv, close_final, close_source, result, profit FROM clv_picks"
                         f" WHERE source IN ({','.join('?' * len(names))}) AND created_at >= ?",
                         (*names, since)).fetchall()
    return [{'fid': r['fixture_id'],
             'clv': r['clv'] if r['close_final'] and market._is_sharp(r['close_source']) else None,
             'profit': r['profit'] if r['result'] in ('win', 'loss', 'push') else None} for r in rows]


def _journal_rows(key, since):
    kind = STRATEGIES[key]['journal']
    out = []

    def add(fid, at, odds, won, clv=None):
        if str(at or '').replace('T', ' ') >= since and odds:
            out.append({'fid': fid, 'clv': clv,
                        'profit': None if won is None else (float(odds) - 1 if won else -1.0)})
    if kind == 'cards':
        from botcore import cards_paper
        for p in cards_paper._load()['picks']:
            if p.get('source') == 'paper_' + key:
                add(p['fid'], p.get('at'), p.get('odds'), _won(p.get('result')), p.get('clv'))
    elif kind in ('live', 'live_exp'):
        from botcore import experiment, live_probable
        want = key[:-len('_live')] if kind == 'live_exp' else None
        for fid, r in live_probable._load().items():
            if experiment.rec_group(r) != want:
                continue
            for pk in (r.get('picks') or {}).values():
                add(fid, _ts_iso(pk.get('ts') or 0), pk.get('odds'), _won(pk.get('result')))
    elif kind == 'live71':
        from botcore import live_probable
        for fid, r in live_probable._load().items():
            p = r.get('l71')
            if p and live_probable.live71_key(r) == key:
                add(fid, _ts_iso(p.get('ts') or 0), p.get('odds'), _won(p.get('result')))
    elif kind == 'ht2':
        from botcore import live_probable
        for fid, r in live_probable._load().items():
            h = r.get('ht2')
            if h:
                add(fid, _ts_iso(h.get('ts') or 0), h.get('odds'), _won(h.get('result')))
    elif kind == 'var':
        from botcore import var_bets
        mk = 'h1_' + key[len('var_'):]
        for b in var_bets._load()['bets']:
            add(b['fixture_id'], b.get('at'), (b.get('odds') or {}).get(mk), _won(var_bets.bet_results(b).get(mk)))
    elif kind == 'late85':
        from botcore import app_tools, late85
        thr = app_tools.late85_odds_min()
        for fid, r in late85._load().items():
            a = r.get('at85') or {}
            if not r.get('signal') or not a.get('over') or a['over'] < thr:
                continue
            ft = r.get('ft')
            won = sum(ft) > sum(a['score']) if isinstance(ft, list) else None
            add(fid, r.get('at85_at') or r.get('date'), a['over'], won)
    return out


def rows_for(key, since=None):
    """Ставки стратегии, записанные начиная с since ('YYYY-MM-DD HH:MM:SS' UTC)."""
    fn = _tracker_rows if 'sources' in STRATEGIES[key] else _journal_rows
    return fn(key, since or '')


# ------------------------------------------------------------
# статистика и решение
# ------------------------------------------------------------
def _by_match(rows, field):
    """Среднее по матчу: ставки на один матч зависимы и считаются одним наблюдением."""
    g = {}
    for r in rows:
        if r[field] is not None:
            g.setdefault(str(r['fid']), []).append(r[field])
    return [sum(v) / len(v) for v in g.values()]


def _mean_t(xs):
    n = len(xs)
    if not n:
        return None, None
    m = sum(xs) / n
    if n < 2:
        return m, None
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    if sd < 1e-9:                    # все значения одинаковы
        return m, math.copysign(99.0, m) if m else 0.0
    return m, m / (sd / math.sqrt(n))


def stats(rows):
    clv, roi = _by_match(rows, 'clv'), [x * 100 for x in _by_match(rows, 'profit')]
    (mc, tc), (mr, tr) = _mean_t(clv), _mean_t(roi)

    def rnd(v, k=2):
        return round(v, k) if v is not None else None
    return {'bets': len(rows), 'n_clv': len(clv), 'clv': rnd(mc), 't_clv': rnd(tc),
            'n_roi': len(roi), 'roi': rnd(mr, 1), 't_roi': rnd(tr)}


def target_of(key):
    return STRATEGIES[key].get('target', 50)


def decide(key, cur, s):
    """-> (новый режим, код, пояснение). Код: wait / good / bad / neutral / off."""
    meta = STRATEGIES[key]
    metric = meta.get('metric', 'clv')
    label = 'CLV' if metric == 'clv' else 'ROI'
    n, m, t = (s['n_clv'], s['clv'], s['t_clv']) if metric == 'clv' else (s['n_roi'], s['roi'], s['t_roi'])
    if cur == 'off':
        return cur, 'off', 'Выключена: ставки не записываются'
    target = target_of(key)
    need = target
    if cur == 'real' and metric == 'clv':
        need = min(N_DOWN_REAL, target)
    if n < need:
        return cur, 'wait', f'Ждём: {n} из {need} матчей' + (f', {label} {m:+.1f}%' if n else '')
    t = t or 0.0
    val = f'{label} {m:+.1f}% (t {t:+.1f}, матчей {n})'
    if m < 0 and t <= T_DOWN:
        return ('paper' if cur == 'real' else 'off'), 'bad', f'{val}: значимый минус'
    floor = MIN_CLV_UP if metric == 'clv' else MIN_ROI_UP
    if n >= target and m >= floor and t >= T_UP:
        if metric == 'clv' and (s['t_roi'] or 0) <= ROI_VETO_T:
            return cur, 'neutral', f"{val}, но ROI {s['roi']:+.1f}% значимо в минусе: ждём"
        return 'real', 'good', f'{val}: перевес подтверждён'
    return cur, 'neutral', f"{val}: {'минус не доказан, ставим дальше' if cur == 'real' else 'перевес не доказан'}"


def _row(state, key):
    r = _rec(state, key)
    s = stats(rows_for(key, r['since']))
    new, code, text = decide(key, r['mode'], s)
    n = s['n_clv'] if STRATEGIES[key].get('metric', 'clv') == 'clv' else s['n_roi']
    return {'key': key, 'name': STRATEGIES[key]['name'], 'metric': STRATEGIES[key].get('metric', 'clv'),
            **r, **s, 'n': n, 'target': target_of(key), 'progress': min(100, round(n / target_of(key) * 100)),
            'next_mode': new, 'verdict': code, 'verdict_text': text}


def overview():
    """Все стратегии с режимом, статистикой и тем, что решил бы автомат сейчас."""
    with _lock:
        state = _load()
        rows = []
        for key in STRATEGIES:
            try:
                rows.append(_row(state, key))
            except Exception as e:
                logger.error(f"strategy_auto {key}: {e}")
        return {'auto': state['auto'], 'last_run': state.get('last_run'), 'strategies': rows,
                'log': list(reversed(state['log'][-20:])),
                'rules': {'t_up': T_UP, 't_down': T_DOWN, 'min_clv': MIN_CLV_UP, 'min_roi': MIN_ROI_UP,
                          'n_down_real': N_DOWN_REAL}}


def _switch(state, key, new, by, reason, now):
    old = _rec(state, key)
    state['strategies'][key] = {'mode': new, 'since': _iso(now), 'manual': by == 'manual'}
    state['log'].append({'at': _iso(now), 'key': key, 'name': STRATEGIES[key]['name'],
                         'from': old['mode'], 'to': new, 'by': by, 'reason': reason})
    logger.info(f"🤖 Стратегия {key}: {old['mode']} -> {new} ({by}: {reason})")


def set_mode(key, new, now=None):
    """Ручной режим: автомат его не трогает, пока не вызван release()."""
    if key not in STRATEGIES:
        raise ValueError('неизвестная стратегия')
    if new not in MODES:
        raise ValueError('режим: real, paper или off')
    with _lock:
        state = _load()
        if _rec(state, key)['mode'] == new:       # тот же режим — просто закрепить, выборку не сбрасываем
            state['strategies'].setdefault(key, {}).update(mode=new, manual=True)
        else:
            _switch(state, key, new, 'manual', 'вручную', now or _utcnow())
        _save(state)


def release(key):
    """Вернуть стратегию автомату (режим остаётся текущим)."""
    if key not in STRATEGIES:
        raise ValueError('неизвестная стратегия')
    with _lock:
        state = _load()
        if key in state['strategies']:
            state['strategies'][key]['manual'] = False
            _save(state)


def set_auto(on):
    """Общий выключатель автомата: режимы остаются, но сами больше не меняются."""
    with _lock:
        state = _load()
        state['auto'] = bool(on)
        _save(state)


# ------------------------------------------------------------
# еженедельный прогон
# ------------------------------------------------------------
def evaluate(now=None):
    """Проверяет стратегии и переключает режимы. -> (переключения, строки всех стратегий)."""
    now = now or _utcnow()
    changes, rows = [], []
    with _lock:
        state = _load()
        for key in STRATEGIES:
            try:
                r = _row(state, key)
            except Exception as e:                # сбой одного журнала не мешает остальным
                logger.exception(f"strategy_auto {key}: {e}")
                continue
            rows.append(r)
            if r['next_mode'] != r['mode'] and state['auto'] and not r['manual']:
                _switch(state, key, r['next_mode'], 'auto', r['verdict_text'], now)
                changes.append(r)
        state['last_run'] = _iso(now)
        _save(state)
    return changes, rows


_ICON = {'real': '🟢', 'paper': '📝', 'off': '⛔'}


def format_message(changes, rows, auto=True):
    lines = ['🤖 Автопереключение стратегий', '']
    if not auto:
        lines.append('Автомат выключен в приложении: режимы не меняются.')
    elif changes:
        for r in changes:
            lines.append(f"{_ICON[r['next_mode']]} {r['name']}: {MODE_RU[r['mode']]} → {MODE_RU[r['next_mode']]}")
            lines.append(f"   {r['verdict_text']}")
    else:
        lines.append('Переключений нет.')
    changed = {r['key'] for r in changes}
    held = [r for r in rows if r['manual'] and r['next_mode'] != r['mode']]
    if held:
        lines += ['', 'Закреплены вручную, хотя автомат переключил бы:']
        lines += [f"• {r['name']}: → {MODE_RU[r['next_mode']]}. {r['verdict_text']}" for r in held]
    for md, title in (('real', 'Реальные'), ('paper', 'Бумага')):
        sub = [r for r in rows if r['mode'] == md and r['key'] not in changed and r['bets']]
        if sub:
            lines += ['', f'{title}:'] + [f"• {r['name']}: {r['verdict_text']}" for r in sub]
    lines += ['', 'Откатить или закрепить режим: приложение → Бумага → «Автопереключение».']
    return '\n'.join(lines)


def weekly_job(now=None, notify=None):
    """Запускается каждый день в 10:15 МСК, работает по понедельникам; если понедельник
    пропущен (перезапуск Render), догоняет на следующий день. -> число переключений или None."""
    now = now or _utcnow()
    with _lock:
        state = _load()
    last = state.get('last_run')
    age = now - datetime.strptime(last, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc) if last else None
    monday = (now + timedelta(hours=3)).weekday() == 0
    due = (monday and (age is None or age > timedelta(days=1))) or (age is not None and age > timedelta(days=7, hours=1))
    if not due:
        return None
    from botcore import app_tools, clv_tracker
    try:
        clv_tracker.settle_results()
    except Exception as e:
        logger.error(f"strategy_auto settle: {e}")
    changes, rows = evaluate(now)
    text = format_message(changes, rows, state['auto'])
    app_tools.add_review(text, kind='report', title='Автопереключение стратегий')
    (notify or app_tools.notify_admin_plain)(text)
    return len(changes)
