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


class OpsLogHandler(logging.Handler):
    """Пишет в журнал WARNING+ и отметки START/END/FAIL фоновых задач."""

    def emit(self, record):
        try:
            if getattr(record, '_ops_seen', False):
                return                      # уже записан другим экземпляром хендлера
            msg = record.getMessage()
            job = _JOB_RE.search(msg) if record.levelno < logging.WARNING else None
            if record.levelno < logging.WARNING and not job:
                return
            record._ops_seen = True
            entry = {'ts': datetime.fromtimestamp(record.created, timezone.utc)
                     .strftime('%Y-%m-%d %H:%M:%S'),
                     'lvl': record.levelname, 'logger': record.name}
            if job:
                entry['job'], entry['event'] = job.group(2), job.group(1)
            else:
                entry['msg'] = _mask(msg)[:600]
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


def summarize_logs(entries, top=40):
    jobs = defaultdict(Counter)
    last_end = {}
    issues = {}
    for e in entries:
        if 'job' in e:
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
    ranked = sorted(issues.values(),
                    key=lambda x: (x['level'] not in ('ERROR', 'CRITICAL'), -x['count']))
    job_list = [{'job': j, 'started': c['START'], 'finished': c['END'], 'failed': c['FAIL'],
                 'last_ok': last_end.get(j)} for j, c in sorted(jobs.items())]
    return {
        'errors': sum(1 for e in entries if e.get('lvl') in ('ERROR', 'CRITICAL') and 'job' not in e),
        'warnings': sum(1 for e in entries if e.get('lvl') == 'WARNING'),
        'distinct_issues': len(issues),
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
        out['logs'] = summarize_logs(_read_entries(now - timedelta(days=days)))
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
