# -*- coding: utf-8 -*-
"""Метка версии страницы: по ней приложение на телефоне понимает, что пора перезагрузиться."""


def test_bot_index_has_stable_version_header():
    from botcore import routes_core  # noqa: F401
    from botcore.common import app
    c = app.test_client()
    page, head = c.get('/'), c.head('/')
    assert page.status_code == 200 and b'id="page-live"' in page.data
    assert page.headers['X-App-Version'] and page.headers['X-App-Version'] == head.headers['X-App-Version']


def test_web_index_has_version_header():
    import web_app
    r = web_app.app.test_client().head('/')
    assert r.status_code == 200 and len(r.headers['X-App-Version']) == 12
