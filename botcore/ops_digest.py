# -*- coding: utf-8 -*-
"""
Еженедельная сводка для внешнего присмотра за ботом (GET /api/admin/weekly_digest).

Отдаёт JSON, по которому можно найти слабые места без доступа к серверу:
  • все CLV-ставки за период (сырые строки clv_picks) и итоги по стратегиям/лигам;
  • журнал проблем: предупреждения и ошибки из логов, сгруппированные по тексту;
  • здоровье фоновых задач: сколько раз каждая запускалась, завершалась и падала.

Журнал пишется в ops_log.jsonl на постоянном диске Render, поэтому переживает
деплои и перезапуски. Секретов в сводке нет: ключи в логах маскируются.

Доступ: заголовок X-Admin-Token (ADMIN_TOKEN из Render → Environment), как у всех /api/*.
"""
import os
import re
import json
import time
import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from threading import Lock

MAX_BYTES = 3 * 1024 * 1024        # при превышении журнал обрезается до половины
_JOB_RE = re.compile(r'(START|END|FAIL): ([\w.\-]+)')
_SECRET_RE = re.compile(
    r'(?i)((?:key|token|secret|apikey|api_key|password)["\']?\s*[=:]\s*["\']?)[^\s&"\',}]+')
_BOT_RE = re.compile(r'bot\d+:[\w-]+')
_NUM_RE = re.compile(r'\d+')

_lock = Lock()
_path = None
_started_at = datetime.now(timezone.utc)


def _log_path():
    global _path
    if _path is None:
        try:
            from app.database.storage import storage
            base = storage.data_dir
        except Exception:
            base = 'data'
        os.makedirs(base, exist_ok=True)
        _path = os.path.join(base, 'ops_log.jsonl')
    return _path


def set_log_path(path):
    """Путь к журналу (тесты подставляют временный файл)."""
    global _path
    _path = path


def _mask(text):
    text = _BOT_RE.sub('bot***', text)
    return _SECRET_RE.sub(r'\1***', text)


def _append(entry):
    path = _log_path()
    line = json.dumps(entry, ensure_ascii=False) + '\n'
    with _lock:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(line)
        try:
            if os.path.getsize(path) > MAX_BYTES:
                with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                    lines = f.readlines()
                tmp = path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    f.writelines(lines[len(lines) // 2:])
                os.replace(tmp, path)
        except OSError:
            pass


# ------------------------------------------------------------
# суточные счётчики: запуски задач и повторы одной и той же записи
# ------------------------------------------------------------
# Отметки START/END пишутся тысячами в сутки (задачи раз в 30 с), и раньше журнал
# обрезался до ~суток. Теперь они идут в счётчики, а в журнал — только проблемы,
# причём одна и та же запись не чаще SIG_DAILY_CAP раз в сутки (остальное — счётчиком).
SIG_DAILY_CAP = 100
STATS_KEEP_DAYS = 35
_FLUSH_EVERY = 60
_stats = None
_stats_dirty_ts = 0.0
_stats_path = None


def _stats_file():
    global _stats_path
    if _stats_path is None:
        _stats_path = os.path.join(os.path.dirname(_log_path()) or '.', 'ops_stats.json')
    return _stats_path


def set_stats_path(path):
    global _stats_path, _stats
    _stats_path, _stats = path, None


def _load_stats():
    global _stats
    if _stats is None:
        try:
            with open(_stats_file(), encoding='utf-8') as f:
                _stats = json.load(f)
        except (OSError, ValueError):
            _stats = {}
    return _stats


def flush_stats(force=False):
    global _stats_dirty_ts
    if _stats is None or not _stats_dirty_ts:
        return
    if not force and time.time() - _stats_dirty_ts < _FLUSH_EVERY:
        return
    for day in sorted(_stats)[:-STATS_KEEP_DAYS]:
        _stats.pop(day, None)
    path = _stats_file()
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(_stats, f, ensure_ascii=False)
    os.replace(tmp, path)
    _stats_dirty_ts = 0.0


def _bump_job(day, ts, job, event):
    global _stats_dirty_ts
    d = _load_stats().setdefault(day, {}).setdefault('jobs', {})
    c = d.setdefault(job, [0, 0, 0, None])        # started, finished, failed, last_ok
    c[{'START': 0, 'END': 1, 'FAIL': 2}[event]] += 1
    if event == 'END':
        c[3] = ts
    if not _stats_dirty_ts:
        _stats_dirty_ts = time.time()


def _over_cap(day, sig):
    """True — запись уже была SIG_DAILY_CAP раз за сутки: только считаем."""
    global _stats_dirty_ts
    day_stats = _load_stats().setdefault(day, {})
    seen = day_stats.setdefault('seen', {})
    seen[sig] = seen.get(sig, 0) + 1
    if seen[sig] <= SIG_DAILY_CAP:
        return False
    if not _stats_dirty_ts:
        _stats_dirty_ts = time.time()
    return True


class OpsLogHandler(logging.Handler):
    """Пишет в журнал WARNING+, а запуски фоновых задач — в суточные счётчики."""

    def emit(self, record):
        try:
            if getattr(record, '_ops_seen', False):
                return                      # уже записан другим экземпляром хендлера
            msg = record.getMessage()
            job = _JOB_RE.search(msg)
            if record.levelno < logging.WARNING and not job:
                return
            record._ops_seen = True
            ts = datetime.fromtimestamp(record.created, timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
            day = ts[:10]
            with _lock:
                if job:
                    _bump_job(day, ts, job.group(2), job.group(1))
                if record.levelno < logging.WARNING:
                    flush_stats()
                    return
                entry = {'ts': ts, 'lvl': record.levelname, 'logger': record.name,
                         'msg': _mask(msg)[:600]}
                capped = _over_cap(day, _signature(entry))
                flush_stats()
            if capped:
                return
            if record.exc_info and record.exc_info[1] is not None:
                entry['exc'] = _mask(f"{type(record.exc_info[1]).__name__}: "
                                     f"{record.exc_info[1]}")[:400]
                if record.levelno >= logging.ERROR and record.exc_info[2] is not None:
                    import traceback
                    tb = traceback.extract_tb(record.exc_info[2])[-3:]
                    entry['where'] = [f"{os.path.basename(f.filename)}:{f.lineno} {f.name}"
                                      for f in tb]
            _append(entry)
        except Exception:
            pass


_handler = None


def install():
    """Подключает хендлер к корневому логгеру и к логгеру бота (у него propagate=False)."""
    global _handler
    if _handler is not None:
        return _handler
    _handler = OpsLogHandler(level=logging.INFO)
    logging.getLogger().addHandler(_handler)
    bot_logger = logging.getLogger('betting_bot')
    bot_logger.addHandler(_handler)
    return _handler


def _read_entries(since):
    path = _log_path()
    if not os.path.exists(path):
        return []
    s = since.strftime('%Y-%m-%d %H:%M:%S')
    out = []
    with _lock:
        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get('ts', '') >= s:
                    out.append(e)
    return out


def _signature(e):
    return f"{e.get('logger', '')}|{_NUM_RE.sub('#', e.get('msg', ''))[:160]}"


def _stats_since(since):
    """Счётчики за сутки начиная с since: (jobs, лишние повторы по сигнатуре)."""
    day0 = since.strftime('%Y-%m-%d')
    with _lock:
        flush_stats(force=True)
        days = {d: v for d, v in _load_stats().items() if d >= day0}
    jobs, extra = {}, Counter()
    for d in sorted(days):
        for j, (st, fin, fail, last) in (days[d].get('jobs') or {}).items():
            c = jobs.setdefault(j, [0, 0, 0, None])
            c[0] += st
            c[1] += fin
            c[2] += fail
            c[3] = last or c[3]
        for sig, n in (days[d].get('seen') or {}).items():
            if n > SIG_DAILY_CAP:
                extra[sig] += n - SIG_DAILY_CAP
    return jobs, extra


def summarize_logs(entries, top=40, job_stats=None, extra_counts=None):
    jobs = defaultdict(Counter)
    last_end = {}
    issues = {}
    for e in entries:
        if 'job' in e:              # старый формат журнала (до суточных счётчиков)
            jobs[e['job']][e['event']] += 1
            if e['event'] == 'END':
                last_end[e['job']] = e['ts']
            continue
        sig = _signature(e)
        it = issues.get(sig)
        if it is None:
            it = issues[sig] = {'level': e['lvl'], 'logger': e['logger'], 'count': 0,
                                'first': e['ts'], 'example': e.get('msg', '')}
            for k in ('exc', 'where'):
                if k in e:
                    it[k] = e[k]
        it['count'] += 1
        it['last'] = e['ts']
        if e['lvl'] in ('ERROR', 'CRITICAL'):
            it['level'] = e['lvl']
    extra_counts = extra_counts or {}
    for sig, it in issues.items():
        if sig in extra_counts:
            it['count'] += extra_counts[sig]
            it['capped'] = True
    for j, (st, fin, fail, last) in (job_stats or {}).items():
        jobs[j]['START'] += st
        jobs[j]['END'] += fin
        jobs[j]['FAIL'] += fail
        if last and last > (last_end.get(j) or ''):
            last_end[j] = last
    ranked = sorted(issues.values(),
                    key=lambda x: (x['level'] not in ('ERROR', 'CRITICAL'), -x['count']))
    job_list = [{'job': j, 'started': c['START'], 'finished': c['END'], 'failed': c['FAIL'],
                 'last_ok': last_end.get(j)} for j, c in sorted(jobs.items())]
    count = lambda lv: sum(it['count'] for it in issues.values() if it['level'] in lv)
    return {
        'errors': count(('ERROR', 'CRITICAL')),
        'warnings': count(('WARNING',)),
        'distinct_issues': len(issues),
        'journal_from': entries[0]['ts'] if entries else None,
        'issues': ranked[:top],
        'jobs': job_list,
    }


def _clv_section(days, now):
    from botcore import clv_tracker as ct
    since = ct._iso(now - timedelta(days=days))
    with ct._conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM clv_picks WHERE kickoff_utc >= ? ORDER BY kickoff_utc", (since,))]
        allr = c.execute("SELECT * FROM clv_picks WHERE kickoff_utc <= ?",
                         (ct._iso(now),)).fetchall()
    started = [r for r in rows if r['kickoff_utc'] and r['kickoff_utc'] <= ct._iso(now)]

    def groups(key):
        g = defaultdict(list)
        for r in started:
            g[r[key] or '?'].append(r)
        return {k: ct._summary(v) for k, v in sorted(g.items(), key=lambda x: -len(x[1]))}

    missing_close = [r['id'] for r in started if not r['close_final']]
    return {
        'period': ct._summary(started),
        'all_time': ct._summary(allr),
        'by_source': groups('source'),
        'by_league': groups('league'),
        'started_without_closing_line': len(missing_close),
        'upcoming': len(rows) - len(started),
        'picks': rows,
        'report_text': ct.build_report(days, now=now),
    }


def _flags():
    try:
        from app.config import Config
    except Exception:
        return {}
    names = ('MARKET_ANCHOR_ENABLED', 'MARKET_STRATEGIES_ENABLED', 'USE_SEASON',
             'LINE_MOVEMENT_SNAPSHOT_INTERVAL_MIN')
    out = {}
    for n in names:
        v = getattr(Config, n, os.getenv(n))
        if v is not None:
            out[n] = v if isinstance(v, (bool, int, float)) else str(v)
    return out


def build_digest(days=7, now=None):
    now = now or datetime.now(timezone.utc)
    out = {
        'generated_at': now.strftime('%Y-%m-%d %H:%M:%S UTC'),
        'days': days,
        'process_started_at': _started_at.strftime('%Y-%m-%d %H:%M:%S UTC'),
        'git_commit': os.getenv('RENDER_GIT_COMMIT', ''),
        'flags': _flags(),
    }
    try:
        out['clv'] = _clv_section(days, now)
    except Exception as e:
        out['clv_error'] = f"{type(e).__name__}: {e}"
    try:
        from botcore import strategy_auto
        out['strategies'] = strategy_auto.overview()
    except Exception as e:
        out['strategies_error'] = f"{type(e).__name__}: {e}"
    try:
        since = now - timedelta(days=days)
        job_stats, extra = _stats_since(since)
        out['logs'] = summarize_logs(_read_entries(since), job_stats=job_stats, extra_counts=extra)
    except Exception as e:
        out['logs_error'] = f"{type(e).__name__}: {e}"
    return out


# ------------------------------------------------------------
# сообщения от внешнего разбора (POST /api/admin/notify)
# ------------------------------------------------------------
TG_LIMIT = 4000
HEADER = '🤖 Claude · разбор'


def split_message(text, limit=TG_LIMIT):
    """Режет текст на куски ≤ limit, по возможности по пустой строке или переносу."""
    text = (text or '').strip()
    parts = []
    while len(text) > limit:
        cut = text.rfind('\n\n', 0, limit)
        if cut < limit // 2:
            cut = text.rfind('\n', 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip('\n')
    if text:
        parts.append(text)
    return parts


def send_admin_message(text, html=False, post=None):
    """Отправляет текст только в личный чат админа (не в канал). Возвращает (ok, ошибка)."""
    from app.config import Config
    if post is None:
        import requests
        post = requests.post
    token = getattr(Config, 'TELEGRAM_TOKEN', '')
    chat_id = getattr(Config, 'ADMIN_CHAT_ID', '')
    if not token or not chat_id:
        return False, 'TELEGRAM_TOKEN или ADMIN_CHAT_ID не заданы'
    parts = split_message(text)
    if not parts:
        return False, 'пустой текст'
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for i, part in enumerate(parts):
        head = HEADER + (f' ({i + 1}/{len(parts)})' if len(parts) > 1 else '')
        body = {'chat_id': chat_id, 'text': f"{head}\n\n{part}", 'disable_web_page_preview': True}
        if html:
            import html as _h
            body['text'] = f"<b>{_h.escape(head)}</b>\n\n{part}"
            body['parse_mode'] = 'HTML'
        r = post(url, json=body, timeout=15)
        if getattr(r, 'status_code', 0) != 200 and html:
            # битая HTML-разметка — повторяем простым текстом, чтобы сообщение не потерялось
            body = {'chat_id': chat_id, 'text': f"{head}\n\n{part}", 'disable_web_page_preview': True}
            r = post(url, json=body, timeout=15)
        if getattr(r, 'status_code', 0) != 200:
            return False, f"Telegram {getattr(r, 'status_code', '?')}: {str(getattr(r, 'text', ''))[:200]}"
        time.sleep(0.5)
    return True, None
