# -*- coding: utf-8 -*-
"""IPTV: каналы из .m3u-плейлиста пользователя и подбор канала к матчу.

Видео через сервер не идёт: приложение открывает выбранный канал в VLC на телефоне,
поток идёт напрямую от IPTV к телефону. Сервер только скачивает плейлист (ссылки на
http страница по https сама загрузить не может) и, если есть, телепрограмму (XMLTV),
чтобы найти канал, где показывают матч.

Ссылка на плейлист хранится в приложении (localStorage) и приходит в теле POST;
на сервере она не сохраняется, в лог не пишется. Запасной вариант — env IPTV_PLAYLIST_URL.
Все маршруты под /api/ — закрыты X-Admin-Token.
"""
import gzip
import hashlib
import logging
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests
from flask import jsonify, request

from botcore.common import app

logger = logging.getLogger(__name__)

PLAYLIST_TTL = 3600            # плейлист в памяти, сек
EPG_TTL = 6 * 3600             # телепрограмма в памяти, сек
PLAYLIST_MAX_BYTES = 40 * 1024 * 1024
EPG_MAX_BYTES = 400 * 1024 * 1024
UA = 'VLC/3.0.20 LibVLC/3.0.20'

_lock = threading.Lock()
_playlists = {}                # key -> {'ts', 'channels', 'epg_url'}
_epg = {}                      # epg_url -> {'ts', 'status', 'progs', 'error'}

# ------------------------------------------------------------
# Разбор m3u
# ------------------------------------------------------------
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')


def parse_m3u(text):
    """-> (channels, epg_url). channel: name, group, logo, tvg_id, tvg_name, url."""
    channels, epg_url = [], ''
    cur = None
    group_line = ''
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith('#EXTM3U'):
            attrs = dict(_ATTR_RE.findall(line))
            epg_url = (attrs.get('url-tvg') or attrs.get('x-tvg-url') or '').split(',')[0].strip()
        elif line.startswith('#EXTINF'):
            attrs = dict(_ATTR_RE.findall(line))
            name = line.rsplit(',', 1)[1].strip() if ',' in line else ''
            cur = {'name': name or attrs.get('tvg-name', ''), 'group': attrs.get('group-title', ''),
                   'logo': attrs.get('tvg-logo', ''), 'tvg_id': attrs.get('tvg-id', ''),
                   'tvg_name': attrs.get('tvg-name', '')}
        elif line.startswith('#EXTGRP:'):
            group_line = line[8:].strip()
        elif line.startswith('#'):
            continue
        else:
            ch = cur or {'name': line.rsplit('/', 1)[-1], 'group': '', 'logo': '', 'tvg_id': '', 'tvg_name': ''}
            if not ch['group'] and group_line:
                ch['group'] = group_line
            ch['url'] = line
            channels.append(ch)
            cur, group_line = None, ''
    return channels, epg_url


def xtream_epg_url(stream_url):
    """Xtream Codes: http://host:port/[live/]user/pass/id[.ts|.m3u8] -> xmltv.php."""
    try:
        p = urlsplit(stream_url)
        parts = [x for x in p.path.split('/') if x]
        if parts and parts[0] in ('live', 'movie', 'series'):
            parts = parts[1:]
        if len(parts) != 3 or not re.match(r'^\d+(\.\w+)?$', parts[2]):
            return ''
        return f'{p.scheme}://{p.netloc}/xmltv.php?username={parts[0]}&password={parts[1]}'
    except Exception:
        return ''


def _key(url):
    return hashlib.sha256(url.encode('utf-8')).hexdigest()


def _download(url, max_bytes):
    r = requests.get(url, headers={'User-Agent': UA}, timeout=(10, 60), stream=True)
    r.raise_for_status()
    buf, size = [], 0
    for chunk in r.iter_content(256 * 1024):
        size += len(chunk)
        if size > max_bytes:
            r.close()
            raise ValueError('слишком большой файл')
        buf.append(chunk)
    return b''.join(buf)


def get_playlist(url, force=False):
    k = _key(url)
    with _lock:
        hit = _playlists.get(k)
        if hit and not force and time.time() - hit['ts'] < PLAYLIST_TTL:
            return hit
    data = _download(url, PLAYLIST_MAX_BYTES)
    if data[:2] == b'\x1f\x8b':
        data = gzip.decompress(data)
    text = data.decode('utf-8', errors='replace')
    if '#EXTINF' not in text:
        raise ValueError('это не m3u-плейлист')
    channels, epg_url = parse_m3u(text)
    if not epg_url:
        epg_url = os.getenv('IPTV_EPG_URL', '').strip()
    if not epg_url:
        for ch in channels[:50]:
            epg_url = xtream_epg_url(ch['url'])
            if epg_url:
                break
    entry = {'ts': time.time(), 'channels': channels, 'epg_url': epg_url}
    with _lock:
        _playlists.clear()          # держим один плейлист: память на Render не резиновая
        _playlists[k] = entry
    return entry


# ------------------------------------------------------------
# Сопоставление названий команд (латиница и кириллица)
# ------------------------------------------------------------
_TR = dict(zip('абвгдезийклмнопрстуфыэ', 'abvgdeziyklmnoprstufye'))
_TR.update({'ё': 'e', 'ж': 'zh', 'х': 'h', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'sch',
            'ъ': '', 'ь': '', 'ю': 'yu', 'я': 'ya'})
_STOP = {'fc', 'fk', 'cf', 'sc', 'ac', 'afc', 'cd', 'sv', 'club', 'the', 'de', 'and', 'vs', 'v',
         'united', 'city', 'utd', 'real', 'sporting', 'athletic', 'town', 'football'}
_SPORT_RE = re.compile(r'sport|спорт|футбол|football|soccer|матч|match|setanta|dazn|eurosport|bein|'
                       r'espn|premier|laliga|liga|serie|bundesliga|ligue|uefa|champions|arena|okko|'
                       r'старт|viaplay|canal\+|sky|tnt|supersport|nova', re.I)


def _translit(s):
    return ''.join(_TR.get(c, c) for c in s.lower())


def _tokens(s):
    return [t for t in re.split(r'[^a-z0-9]+', _translit(s)) if len(t) >= 3 and t not in _STOP]


def _variants(tok):
    out = {tok[:5]}
    for a, b in (('yu', 'ju'), ('ya', 'ja'), ('h', 'ch'), ('ts', 'z'), ('iy', 'y'), ('k', 'c')):
        if a in tok:
            out.add(tok.replace(a, b)[:5])
    return out


def team_keys(name):
    keys = set()
    for t in _tokens(name):
        keys |= _variants(t)
    return keys


def text_keys(text):
    return team_keys(text)


def is_sport_channel(ch):
    return bool(_SPORT_RE.search(f"{ch.get('group', '')} {ch.get('name', '')}"))


# ------------------------------------------------------------
# Телепрограмма (XMLTV): только спортивные каналы плейлиста, окно −6ч..+24ч
# ------------------------------------------------------------
def _xmltv_time(s):
    s = (s or '').strip()
    try:
        if len(s) > 14:
            return datetime.strptime(s[:20].strip(), '%Y%m%d%H%M%S %z')
        return datetime.strptime(s[:14], '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
    except Exception:
        return None


class _Capped:
    """Читает поток с ограничением размера; первые 2 байта (gzip?) видны заранее в head."""
    def __init__(self, raw, cap):
        self.raw, self.cap, self.n = raw, cap, 0
        self.head = raw.read(2) or b''
        self._pre = self.head

    def read(self, n=-1):
        n = n if n and n > 0 else 1 << 16
        if self._pre:
            b, self._pre = self._pre[:n], self._pre[n:]
            if len(b) < n:
                b += self.raw.read(n - len(b)) or b''
        else:
            b = self.raw.read(n) or b''
        self.n += len(b)
        if self.n > self.cap:
            raise ValueError('телепрограмма слишком большая')
        return b


def parse_xmltv(fileobj, wanted_ids, now=None):
    """-> {channel_id: [(start, stop, title, desc)]} только для wanted_ids (нижний регистр)."""
    now = now or datetime.now(timezone.utc)
    lo, hi = now - timedelta(hours=6), now + timedelta(hours=24)
    names = {}
    progs = {}
    for _, el in ET.iterparse(fileobj, events=('end',)):
        tag = el.tag
        if tag == 'channel':
            cid = (el.get('id') or '').lower()
            names[cid] = [(d.text or '').strip().lower() for d in el.findall('display-name')]
            el.clear()
        elif tag == 'programme':
            cid = (el.get('channel') or '').lower()
            if cid in wanted_ids or any(n in wanted_ids for n in names.get(cid, ())):
                st, sp = _xmltv_time(el.get('start')), _xmltv_time(el.get('stop'))
                if st and sp and sp >= lo and st <= hi:
                    title = (el.findtext('title') or '').strip()
                    desc = (el.findtext('desc') or '').strip()[:300]
                    progs.setdefault(cid, []).append((st, sp, title, desc))
            el.clear()
    # display-name -> id, чтобы находить канал и по имени
    alias = {}
    for cid, ns in names.items():
        for n in ns:
            alias.setdefault(n, cid)
    return progs, alias


def _load_epg(url, wanted_ids):
    try:
        r = requests.get(url, headers={'User-Agent': UA}, timeout=(10, 120), stream=True)
        r.raise_for_status()
        r.raw.decode_content = True
        raw = _Capped(r.raw, EPG_MAX_BYTES)
        if raw.head == b'\x1f\x8b':
            f = gzip.GzipFile(fileobj=raw)
        else:
            f = raw
        progs, alias = parse_xmltv(f, wanted_ids)
        r.close()
        entry = {'ts': time.time(), 'status': 'ok', 'progs': progs, 'alias': alias, 'error': ''}
        logger.info('IPTV: телепрограмма загружена, каналов с передачами %d', len(progs))
    except Exception as e:
        logger.warning('IPTV: телепрограмма не загрузилась: %s', type(e).__name__)
        entry = {'ts': time.time(), 'status': 'error', 'progs': {}, 'alias': {}, 'error': str(e)[:120]}
    with _lock:
        _epg.clear()
        _epg[url] = entry


def get_epg(url, channels):
    """Не ждёт: при первом обращении запускает загрузку в фоне и возвращает status=loading."""
    with _lock:
        hit = _epg.get(url)
        if hit and (hit['status'] == 'loading' or time.time() - hit['ts'] < EPG_TTL):
            return hit
        _epg[url] = {'ts': time.time(), 'status': 'loading', 'progs': {}, 'alias': {}, 'error': ''}
    wanted = set()
    for ch in channels:
        if is_sport_channel(ch):
            for v in (ch.get('tvg_id'), ch.get('tvg_name'), ch.get('name')):
                if v:
                    wanted.add(v.strip().lower())
    threading.Thread(target=_load_epg, args=(url, wanted), daemon=True).start()
    return _epg[url]


# ------------------------------------------------------------
# Подбор каналов к матчу
# ------------------------------------------------------------
def suggest(channels, epg, home, away, league='', kickoff=None, now=None, limit=8):
    now = now or datetime.now(timezone.utc)
    at = kickoff or now
    hk, ak = team_keys(home), team_keys(away)
    out = []
    progs, alias = (epg or {}).get('progs') or {}, (epg or {}).get('alias') or {}
    if progs and (hk or ak):
        for i, ch in enumerate(channels):
            cid = None
            for v in (ch.get('tvg_id'), ch.get('tvg_name'), ch.get('name')):
                v = (v or '').strip().lower()
                if v in progs:
                    cid = v
                    break
                if v in alias and alias[v] in progs:
                    cid = alias[v]
                    break
            if not cid:
                continue
            best = None
            for st, sp, title, desc in progs[cid]:
                tk = text_keys(f'{title} {desc}')
                h, a = bool(hk & tk), bool(ak & tk)
                if not (h or a):
                    continue
                # передача должна идти около начала матча (повторы через сутки не берём)
                if kickoff and (sp < at - timedelta(minutes=30) or st > at + timedelta(hours=3)):
                    continue
                if not kickoff and sp < now:
                    continue
                teams = 2 if h and a else 1
                score = teams + (1 if st <= now <= sp else 0)
                if not best or score > best[0]:
                    best = (score, st, title, teams)
            # одна команда в названии — только на спортивном канале («Ливерпуль: город музыки»)
            if best and (best[3] == 2 or is_sport_channel(ch)):
                out.append({'i': i, 'name': ch['name'], 'group': ch['group'], 'logo': ch['logo'],
                            'why': 'epg', 'score': best[0], 'title': best[2],
                            'start': best[1].astimezone(timezone(timedelta(hours=3))).strftime('%H:%M')})
        out.sort(key=lambda x: -x['score'])
    if len(out) < limit and league:
        lk = text_keys(league)
        seen = {x['i'] for x in out}
        for i, ch in enumerate(channels):
            if i in seen or not lk:
                continue
            if lk & text_keys(ch['name']):
                out.append({'i': i, 'name': ch['name'], 'group': ch['group'], 'logo': ch['logo'],
                            'why': 'league', 'score': 0, 'title': '', 'start': ''})
                if len(out) >= limit:
                    break
    return out[:limit]


# ------------------------------------------------------------
# Маршруты
# ------------------------------------------------------------
def _playlist_url():
    body = request.get_json(silent=True) or {}
    url = (body.get('playlist') or '').strip() or os.getenv('IPTV_PLAYLIST_URL', '').strip()
    if not url or not re.match(r'^https?://', url, re.I):
        return None, body
    return url, body


def _err(e):
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return f'IPTV ответил кодом {e.response.status_code}'
    if isinstance(e, requests.RequestException):
        return 'IPTV-сервер не отвечает серверу бота (возможно, блокирует адреса хостинга)'
    return str(e)[:150]


def _ch_out(i, ch):
    return {'i': i, 'name': ch['name'], 'group': ch['group'], 'logo': ch['logo'], 'url': ch['url']}


@app.route('/api/iptv/channels', methods=['POST'])
def api_iptv_channels():
    url, body = _playlist_url()
    if not url:
        return jsonify({'status': 'error', 'error': 'Укажите ссылку на плейлист в Настройках'}), 400
    try:
        pl = get_playlist(url, force=bool(body.get('refresh')))
    except Exception as e:
        return jsonify({'status': 'error', 'error': _err(e)}), 502
    chs = pl['channels']
    return jsonify({'status': 'ok', 'count': len(chs), 'epg': bool(pl['epg_url']),
                    'channels': [_ch_out(i, c) for i, c in enumerate(chs)]})


@app.route('/api/iptv/suggest', methods=['POST'])
def api_iptv_suggest():
    url, body = _playlist_url()
    if not url:
        return jsonify({'status': 'error', 'error': 'Укажите ссылку на плейлист в Настройках'}), 400
    try:
        pl = get_playlist(url)
    except Exception as e:
        return jsonify({'status': 'error', 'error': _err(e)}), 502
    epg = get_epg(pl['epg_url'], pl['channels']) if pl['epg_url'] else None
    kickoff = None
    try:
        if body.get('kickoff_ts'):
            kickoff = datetime.fromtimestamp(float(body['kickoff_ts']), timezone.utc)
    except Exception:
        kickoff = None
    items = suggest(pl['channels'], epg, body.get('home') or '', body.get('away') or '',
                    body.get('league') or '', kickoff)
    for it in items:
        it['url'] = pl['channels'][it['i']]['url']
    return jsonify({'status': 'ok', 'epg_status': epg['status'] if epg else 'none',
                    'epg_error': (epg or {}).get('error', ''), 'channels': items})
