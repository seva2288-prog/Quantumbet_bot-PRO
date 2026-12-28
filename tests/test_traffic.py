# -*- coding: utf-8 -*-
"""Экономия трафика Render: сжатие ответов и внутренний адрес бота в прокси."""
import gzip
import json

import pytest
import requests
from flask import Flask, jsonify

import web_app
from botcore.http_gzip import enable_gzip

GZ = {'Accept-Encoding': 'gzip'}


@pytest.fixture
def client():
    app = Flask('t', root_path=web_app._ROOT, static_folder='static')
    enable_gzip(app)
    app.add_url_rule('/big', 'big', view_func=lambda: jsonify([{'home': 'Милан'}] * 500))
    app.add_url_rule('/small', 'small', view_func=lambda: jsonify({'a': 1}))
    return app.test_client()


def test_json_is_compressed_only_on_request(client):
    plain, packed = client.get('/big'), client.get('/big', headers=GZ)
    assert 'Content-Encoding' not in plain.headers
    assert packed.headers['Content-Encoding'] == 'gzip'
    assert int(packed.headers['Content-Length']) == len(packed.data) < len(plain.data) / 5
    assert gzip.decompress(packed.data) == plain.data
    assert 'Content-Encoding' not in client.get('/small', headers=GZ).headers


def test_static_compressed_and_304_still_works(client):
    url = '/static/js/01-core.js'
    r = client.get(url, headers=GZ)
    assert r.headers['Content-Encoding'] == 'gzip'
    assert gzip.decompress(r.data) == client.get(url).data
    again = client.get(url, headers={**GZ, 'If-None-Match': r.headers['ETag']})
    assert again.status_code == 304 and not again.data
    img = client.get('/static/icons/icon-192x192.png', headers=GZ)
    assert img.status_code == 200 and 'Content-Encoding' not in img.headers


def _resp(data):
    r = requests.Response()
    r.status_code = 200
    r._content = json.dumps(data).encode()
    r.headers['Content-Type'] = 'application/json'
    return r


@pytest.fixture
def net(monkeypatch):
    """Подменяет сеть: calls — журнал адресов, down — что внутренний адрес делает при запросе /api."""
    state = {'calls': [], 'health': True, 'down': None}

    def fake_request(method, url, **kw):
        state['calls'].append((method, url))
        if url.startswith(web_app.BOT_INTERNAL_URL) and state['down']:
            raise state['down']
        return _resp([1] * 1000)

    def fake_get(url, **kw):
        if not state['health']:
            raise requests.exceptions.ConnectionError('нет такого адреса')
        return _resp({'status': 'ok'})

    monkeypatch.setattr(web_app.requests, 'request', fake_request)
    monkeypatch.setattr(web_app.requests, 'get', fake_get)
    monkeypatch.setattr(web_app, '_internal', {'ok': False, 'checked': None})
    return state


def test_proxy_uses_internal_address_and_compresses(net):
    r = web_app.app.test_client().get('/api/live', headers=GZ)
    assert net['calls'] == [('GET', web_app.BOT_INTERNAL_URL + '/api/live')]
    assert json.loads(gzip.decompress(r.data)) == [1] * 1000


def test_proxy_falls_back_to_public_address(net):
    net['health'] = False
    assert web_app.app.test_client().get('/api/live').status_code == 200
    assert net['calls'] == [('GET', web_app.BOT_URL + '/api/live')]


def test_lost_internal_address_retries_get_but_not_post(net):
    c = web_app.app.test_client()
    net['down'] = requests.exceptions.ConnectionError('обрыв')
    assert c.get('/api/live').status_code == 200
    assert [u for _, u in net['calls']] == [web_app.BOT_INTERNAL_URL + '/api/live', web_app.BOT_URL + '/api/live']
    web_app._internal.update(ok=True)
    net['calls'].clear()
    assert c.post('/api/my_bets', json={}).status_code == 502
    assert len(net['calls']) == 1
