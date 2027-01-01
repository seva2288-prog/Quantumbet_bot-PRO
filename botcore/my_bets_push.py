# -*- coding: utf-8 -*-
"""
Уведомления в Telegram по «Моим ставкам»: гол, красная карточка, результат ставки.

Следим только за матчами, где пользователь записал свою ставку (есть fixture_id и время начала),
от начала матча до конца основного времени. Раз в MY_BETS_PUSH_SECONDS секунд — один запрос
/fixtures?ids=... на все такие матчи (до 20 в запросе), в ответе сразу счёт, статус и события.
Нет идущих матчей со ставками — нет запросов.

  гол       — счёт вырос. Отправляем сразу, если число голов в событиях совпало со счётом, иначе
              ждём следующего прохода: API-Football иногда «мигает» счётом (0:1 ↔ 0:0);
  счёт упал — об отмене гола пишет botcore/var_bets.py; если события VAR так и не появилось
              за DROP_WAIT_SEC, сами сообщаем исправленный счёт, чтобы прошлое сообщение не обманывало;
  красная   — оба тайма. Общее уведомление о красной в 1-м тайме (var_bets) по этим матчам
              не отправляется, чтобы не приходило два одинаковых;
  результат — по счёту основного времени, сразу после свистка; здесь же ставка рассчитывается.
              Исход, вписанный вручную, бот не рассчитывает и просит отметить его в приложении.

Тексты только с фактами. Состояние: data/my_bets_push.json. Флаг MY_BETS_PUSH_ENABLED.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from threading import Lock

from botcore import market, my_bets
from botcore.common import DATA_DIR, logger

WATCH_HOURS = 6          # сколько после начала матча ждать его конца
DROP_WAIT_SEC = 120      # сколько ждать событие VAR, если счёт уменьшился
KICKOFF_RETRY_MIN = 30   # как часто искать время начала, если его нет в ставке
_AFTER_90 = ('ET', 'BT', 'P', 'AET', 'PEN', 'FT')
_LIVE = ('1H', 'HT', '2H', 'LIVE', 'INT', 'SUSP')
_FMT = '%Y-%m-%d %H:%M:%S'

_path = None
_lock = Lock()
_kickoff_tried = {}


def set_path(p):
    global _path
    _path = p
    _kickoff_tried.clear()


def _file():
    return _path or os.path.join(DATA_DIR, 'my_bets_push.json')


def _load():
    try:
        with open(_file(), 'r', encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save(d):
    with _lock:
        tmp = _file() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(tmp, _file())


def enabled():
    from app.config import Config
    return getattr(Config, 'MY_BETS_PUSH_ENABLED', True)


def active_bets(now=None, state=None):
    """{fixture_id (str): [ставки]} — матч начался не больше WATCH_HOURS назад, о результате ещё не писали."""
    now = now or datetime.now(timezone.utc)
    state = _load() if state is None else state
    with my_bets._conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM my_bets WHERE fixture_id IS NOT NULL AND kickoff_utc <= ? AND kickoff_utc > ? ORDER BY id",
            (now.strftime(_FMT), (now - timedelta(hours=WATCH_HOURS)).strftime(_FMT)))]
    out = {}
    for b in rows:
        rec = state.get(str(b['fixture_id']))
        if b['id'] in ((rec or {}).get('done') or []):
            continue
        if b['result'] != 'pending' and rec is None:
            continue             # рассчитана до того, как мы начали следить за матчем
        out.setdefault(str(b['fixture_id']), []).append(b)
    return out


def watched_fids():
    """Матчи, о красных карточках которых пишет этот модуль (для var_bets)."""
    if not enabled():
        return set()
    try:
        return set(active_bets())
    except Exception as e:
        logger.warning(f"my_bets_push watched: {e}")
        return set()


# ------------------------------------------------------------
# тексты
# ------------------------------------------------------------
def _money(x):
    return f'{x:.2f}'.rstrip('0').rstrip('.')


def _bet_name(b):
    return f"{b['selection']} @ {b['odds']:.2f}, сумма {_money(b['stake'])}"


def _title(f, score):
    t = f.get('teams') or {}
    return f"{(t.get('home') or {}).get('name')} – {(t.get('away') or {}).get('name')} {score[0]}:{score[1]}"


def _live_bets(bets, score):
    from botcore.live_extras import bet_status
    out = []
    for b in bets:
        st = bet_status(b['selection'], *score) if b['selection'] in market.ALL_SELECTIONS else None
        out.append(f"Ставка: {_bet_name(b)}" + (f"\n{st['text']}" if st else ''))
    return out


def goal_events(events):
    return [e for e in events or [] if (e.get('type') or '').lower() == 'goal'
            and (e.get('detail') or '') != 'Missed Penalty'
            and (e.get('comments') or '') != 'Penalty Shootout']


def goal_text(f, score, scorers, bets):
    from botcore.var_bets import _minute
    lines = ['⚽ ' + ('Гол' if len(scorers) < 2 else 'Голы'), _title(f, score)]
    for ev in scorers:
        kind = {'Own Goal': ' (автогол)', 'Penalty': ' (пенальти)'}.get(ev.get('detail'), '')
        lines.append(f"{_minute(ev)} {(ev.get('player') or {}).get('name') or ''}".rstrip() + kind)
    if not scorers:
        el = ((f.get('fixture') or {}).get('status') or {}).get('elapsed')
        if el:
            lines.append(f"Сейчас {el}'")
    return '\n'.join(lines + _live_bets(bets, score))


def red_text(f, ev, score, bets):
    from botcore.var_bets import _minute
    who = ', '.join(x for x in ((ev.get('team') or {}).get('name'), (ev.get('player') or {}).get('name')) if x)
    second = 'second yellow' in (ev.get('detail') or '').lower()
    return '\n'.join(['🟥 Красная карточка' + (' (вторая жёлтая)' if second else ''), _title(f, score),
                      f"{_minute(ev)} {who or 'команда не указана'}"] + _live_bets(bets, score))


_RESULT = {'win': '✅ Выигрыш', 'loss': '❌ Проигрыш', 'push': '↩️ Возврат', 'void': '↩️ Возврат',
           'half_win': '✅ Половина выигрыша', 'half_loss': '❌ Половина проигрыша'}


def result_text(f, score, bets, short):
    if score is None:
        t = f.get('teams') or {}
        lines = ['🏁 Матч не сыгран', f"{(t.get('home') or {}).get('name')} – {(t.get('away') or {}).get('name')}"]
    else:
        lines = ['🏁 ' + ('Матч окончен' if short not in ('ET', 'BT', 'P', 'AET', 'PEN')
                         else 'Основное время окончено'), _title(f, score)]
    for b in bets:
        lines.append(f"Ставка: {_bet_name(b)}")
        if b['result'] == 'pending':
            lines.append('Отметьте результат в «Моих ставках»: этот исход бот не рассчитывает')
        else:
            p = b['profit'] or 0
            lines.append(_RESULT.get(b['result'], b['result']) + (f" {'+' if p > 0 else '−'}{_money(abs(p))}" if p else ''))
    return '\n'.join(lines)


# ------------------------------------------------------------
# один матч
# ------------------------------------------------------------
def _pair(d):
    d = d or {}
    return None if d.get('home') is None or d.get('away') is None else [int(d['home']), int(d['away'])]


def _add(rec, text):
    # el=-99: чтобы var_bets._queue_push не принял эту запись за повтор красной карточки
    rec.setdefault('push', []).append({'kind': 'my', 'el': -99, 'team': None, 'text': text, 'tries': 0, 'ok': False})


def _var_covers():
    """Об отмене гола по событию VAR напишет var_bets."""
    from app.config import Config
    return getattr(Config, 'VAR_BETS_ENABLED', True) and getattr(Config, 'VAR_PUSH_ENABLED', True)


def _track_live(rec, f, score, events, bets, now):
    from botcore import var_bets
    cancels = sum(1 for e in events if var_bets.is_goal_cancel(e))
    told = rec['score']
    if score == told:
        rec.pop('cand', None)
        rec.pop('drop_at', None)
    elif score[0] > told[0] or score[1] > told[1]:
        goals = goal_events(events)
        exact = len(goals) == sum(score)
        if exact or rec.get('cand') == score:
            n_new = sum(score) - sum(told)
            _add(rec, goal_text(f, score, goals[-n_new:] if exact and n_new > 0 else [], bets))
            rec.update(score=score, cancels=cancels)
            rec.pop('cand', None)
        else:
            rec['cand'] = score
        rec.pop('drop_at', None)
    else:
        rec.pop('cand', None)
        by_var = cancels > rec.get('cancels', 0)
        since = rec.setdefault('drop_at', now.strftime(_FMT))
        waited = (now - datetime.strptime(since, _FMT).replace(tzinfo=timezone.utc)).total_seconds()
        if by_var or waited >= DROP_WAIT_SEC:
            if not (by_var and _var_covers()):
                _add(rec, '\n'.join(['Счёт исправлен' + (': гол отменён' if by_var else ''),
                                     _title(f, score) + f" (было {told[0]}:{told[1]})"] + _live_bets(bets, score)))
            rec.update(score=score, cancels=cancels)
            rec.pop('drop_at', None)
    for ev in events:
        if var_bets.is_red_card(ev):
            var_bets._queue_push(rec, ev, red_text(f, ev, score, bets), 'red')


def _finish(rec, f, bets, short, now):
    """Матч сыгран (основное время) или не состоялся: расчёт и сообщение о результате."""
    from botcore import clv_tracker
    sc = f.get('score') or {}
    score = None
    if short in _AFTER_90:
        score = _pair(sc.get('fulltime'))
        if score is None and short in ('FT', 'AET', 'PEN'):
            score = _pair(f.get('goals'))
        if score is None:
            return
    ready = []
    for b in bets:
        b = my_bets.get_bet(b['id'])          # могли удалить или отметить вручную, пока шёл запрос
        if not b:
            continue
        if b['result'] == 'pending' and score is not None:
            res = clv_tracker.outcome(b['selection'], *score)
            if res:
                b = my_bets.set_result(b['id'], res, now)
        elif b['result'] == 'pending':
            continue     # перенос, отмена, техническое поражение: рассчитает my_bets.settle, тогда и напишем
        ready.append(b)
    if ready:
        _add(rec, result_text(f, score, ready, short))
        rec.setdefault('done', []).extend(b['id'] for b in ready)


def _on_fixture(state, f, bets, now):
    from botcore import var_bets
    fid = str((f.get('fixture') or {}).get('id'))
    short = ((f.get('fixture') or {}).get('status') or {}).get('short')
    if not short or short in ('NS', 'TBD'):
        return
    events = f.get('events') or []
    score = _pair(f.get('goals'))
    rec = state.get(fid)
    if rec is None:
        # впервые видим матч: что было до записи ставки, не пересказываем
        rec = state[fid] = {'score': score or [0, 0], 'push': [], 'done': [],
                            'cancels': sum(1 for e in events if var_bets.is_goal_cancel(e))}
        for ev in events:
            if var_bets.is_red_card(ev):
                var_bets._queue_push(rec, ev, '', 'red', done=True)
    rec['seen'] = now.strftime(_FMT)
    if short in _LIVE:
        if score:
            _track_live(rec, f, score, events, bets, now)
    else:
        _finish(rec, f, bets, short, now)


# ------------------------------------------------------------
# задача
# ------------------------------------------------------------
def _fill_kickoffs(request, now):
    """Ставка на матч бота без времени начала: берём время из API, иначе её не отследить и не рассчитать."""
    with my_bets._conn() as c:
        fids = [r[0] for r in c.execute(
            "SELECT DISTINCT fixture_id FROM my_bets WHERE fixture_id IS NOT NULL AND kickoff_utc IS NULL"
            " AND result='pending' AND created_at > ?", ((now - timedelta(days=8)).strftime(_FMT),))]
    fids = [x for x in fids if x not in _kickoff_tried
            or now - _kickoff_tried[x] > timedelta(minutes=KICKOFF_RETRY_MIN)][:20]
    if not fids:
        return
    _kickoff_tried.update({x: now for x in fids})
    for f in (request('/fixtures', {'ids': '-'.join(map(str, fids))}) or {}).get('response') or []:
        fx = f.get('fixture') or {}
        if fx.get('timestamp'):
            kick = datetime.fromtimestamp(int(fx['timestamp']), timezone.utc).strftime(_FMT)
            with my_bets._lock, my_bets._conn() as c:
                c.execute("UPDATE my_bets SET kickoff_utc=? WHERE fixture_id=? AND kickoff_utc IS NULL",
                          (kick, fx.get('id')))


def my_bets_push_job(request=None, now=None):
    """Один проход. -> за сколькими матчами следим."""
    from botcore import var_bets
    now = now or datetime.now(timezone.utc)
    request = request or var_bets._api()
    _fill_kickoffs(request, now)
    state = _load()
    active = active_bets(now, state)
    # недоставленные сообщения дошлём, даже если по ставкам всё закончено
    unsent = any(not p['ok'] and p['tries'] < var_bets.PUSH_TRIES for r in state.values() for p in r.get('push') or [])
    if not active and not unsent:
        return 0
    fids = sorted(active)
    for i in range(0, len(fids), 20):
        for f in (request('/fixtures', {'ids': '-'.join(fids[i:i + 20])}) or {}).get('response') or []:
            fid = str((f.get('fixture') or {}).get('id'))
            try:
                if fid in active:
                    _on_fixture(state, f, active[fid], now)
            except Exception as e:
                logger.warning(f"my_bets_push {fid}: {e}")
    cutoff = (now - timedelta(hours=WATCH_HOURS * 2)).strftime(_FMT)
    for fid in [k for k, v in state.items() if (v.get('seen') or '') < cutoff]:
        state.pop(fid)
    _save(state)                 # до отправки: сбой при отправке не должен повторить расчёт
    for rec in state.values():
        var_bets._send_pushes(rec)
    _save(state)
    return len(active)
