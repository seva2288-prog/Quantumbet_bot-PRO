# -*- coding: utf-8 -*-
"""IPTV: разбор m3u, телепрограмма, подбор канала к матчу, маршруты. Без сети."""
import io
from datetime import datetime, timezone

import pytest

pytest.importorskip('flask')

from botcore import iptv  # noqa: E402

M3U = '''#EXTM3U url-tvg="http://epg.example/epg.xml.gz"
#EXTINF:-1 tvg-id="match.prem" tvg-logo="http://l/1.png" group-title="Спорт",Матч! Премьер
http://iptv.example:8080/live/user/pass/101.ts
#EXTINF:-1 tvg-id="first" group-title="Общие",Первый канал
http://iptv.example:8080/live/user/pass/102.ts
#EXTINF:-1 tvg-id="setanta1" group-title="Sport",Setanta Sports 1
http://iptv.example:8080/live/user/pass/103.ts
#EXTINF:-1 group-title="Sport",LaLiga TV
http://iptv.example:8080/live/user/pass/104.ts
'''

XML = '''<?xml version="1.0" encoding="UTF-8"?>
<tv>
<channel id="match.prem"><display-name>Match Premier</display-name></channel>
<channel id="setanta1"><display-name>Setanta Sports 1</display-name></channel>
<channel id="first"><display-name>Pervy</display-name></channel>
<programme start="20261220190000 +0300" stop="20261220211500 +0300" channel="match.prem">
  <title>Футбол. Премьер-лига. Ливерпуль - Челси. Прямая трансляция</title></programme>
<programme start="20261220190000 +0300" stop="20261220211500 +0300" channel="setanta1">
  <title>Football. Juventus v Napoli</title></programme>
<programme start="20261220190000 +0300" stop="20261220211500 +0300" channel="first">
  <title>Ливерпуль: город музыки</title></programme>
<programme start="20261221190000 +0300" stop="20261221211500 +0300" channel="setanta1">
  <title>Replay: Liverpool v Chelsea</title></programme>
</tv>'''.encode('utf-8')

NOW = datetime(2026, 12, 20, 16, 30, tzinfo=timezone.utc)


def test_parse_m3u():
    chs, epg = iptv.parse_m3u(M3U)
    assert epg == 'http://epg.example/epg.xml.gz'
    assert len(chs) == 4
    assert chs[0] == {'name': 'Матч! Премьер', 'group': 'Спорт', 'logo': 'http://l/1.png',
                      'tvg_id': 'match.prem', 'tvg_name': '',
                      'url': 'http://iptv.example:8080/live/user/pass/101.ts'}


def test_xtream_epg_url():
    assert iptv.xtream_epg_url('http://h:8080/live/u/p/101.ts') == 'http://h:8080/xmltv.php?username=u&password=p'
    assert iptv.xtream_epg_url('http://h:8080/u/p/101') == 'http://h:8080/xmltv.php?username=u&password=p'
    assert iptv.xtream_epg_url('http://cdn.example/hls/stream/index.m3u8') == ''


def test_team_keys_cyrillic_latin():
    assert iptv.team_keys('Liverpool') & iptv.text_keys('Ливерпуль - Челси')
    assert iptv.team_keys('Chelsea') & iptv.text_keys('Ливерпуль - Челси')
    assert iptv.team_keys('Juventus') & iptv.text_keys('Ювентус - Наполи')
    assert not iptv.team_keys('Arsenal') & iptv.text_keys('Ливерпуль - Челси')


def _epg():
    chs, _ = iptv.parse_m3u(M3U)
    wanted = {'match.prem', 'setanta1', 'first'}
    progs, alias = iptv.parse_xmltv(io.BytesIO(XML), wanted, now=NOW)
    return chs, {'status': 'ok', 'progs': progs, 'alias': alias}


def test_suggest_by_epg():
    chs, epg = _epg()
    kick = datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc)
    out = iptv.suggest(chs, epg, 'Liverpool', 'Chelsea', 'Premier League', kick, now=NOW)
    assert out[0]['name'] == 'Матч! Премьер' and out[0]['why'] == 'epg' and out[0]['start'] == '19:00'
    # «Первый канал» — одна команда в названии и не спорт: не предлагаем; повтор через сутки тоже
    assert all(x['name'] != 'Первый канал' for x in out)
    assert [x for x in out if x['name'] == 'Setanta Sports 1'] == []


def test_suggest_league_fallback():
    chs, _ = iptv.parse_m3u(M3U)
    out = iptv.suggest(chs, None, 'Barcelona', 'Sevilla', 'LaLiga', None, now=NOW)
    assert [x['name'] for x in out] == ['LaLiga TV']


def test_capped_gzip_detect():
    import gzip
    raw = io.BytesIO(gzip.compress(XML))
    c = iptv._Capped(raw, 10 ** 6)
    assert c.head == b'\x1f\x8b'
    progs, _ = iptv.parse_xmltv(gzip.GzipFile(fileobj=c), {'setanta1'}, now=NOW)
    assert list(progs) == ['setanta1']


def test_routes(monkeypatch):
    from botcore import common
    monkeypatch.setattr(common, 'ADMIN_TOKEN', 'tok')
    chs, epg = _epg()
    monkeypatch.setattr(iptv, 'get_playlist', lambda url, force=False: {
        'ts': 0, 'channels': chs, 'epg_url': 'http://epg.example/epg.xml.gz'})
    monkeypatch.setattr(iptv, 'get_epg', lambda url, channels: epg)
    c = common.app.test_client()
    assert c.post('/api/iptv/channels', json={'playlist': 'http://x/p.m3u'}).status_code == 401
    h = {'X-Admin-Token': 'tok'}
    r = c.post('/api/iptv/channels', json={'playlist': 'http://x/p.m3u'}, headers=h).get_json()
    assert r['count'] == 4 and r['channels'][2]['url'].endswith('/103.ts')
    monkeypatch.delenv('IPTV_PLAYLIST_URL', raising=False)
    assert c.post('/api/iptv/channels', json={}, headers=h).status_code == 400
    kick = datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc).timestamp()
    r = c.post('/api/iptv/suggest', json={'playlist': 'http://x/p.m3u', 'home': 'Juventus', 'away': 'Napoli',
                                          'kickoff_ts': kick}, headers=h).get_json()
    assert r['epg_status'] == 'ok' and r['channels'][0]['name'] == 'Setanta Sports 1'
    assert r['channels'][0]['url'].endswith('/103.ts')
