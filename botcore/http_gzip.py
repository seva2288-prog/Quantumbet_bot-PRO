# -*- coding: utf-8 -*-
"""Сжатие ответов Flask: трафик Render платный, а JSON и JS сжимаются в 5-10 раз."""
import gzip

from flask import request

MIN_BYTES = 1024
_TEXT = {'application/json', 'application/javascript', 'image/svg+xml'}


def _compress(resp):
    if (request.method == 'HEAD' or resp.status_code != 200 or resp.is_streamed and not resp.direct_passthrough
            or resp.headers.get('Content-Encoding')
            or not (resp.mimetype in _TEXT or (resp.mimetype or '').startswith('text/'))):
        return resp
    resp.vary.add('Accept-Encoding')
    if not request.accept_encodings['gzip']:
        return resp
    resp.direct_passthrough = False          # send_file/static отдают файл потоком
    body = resp.get_data()
    if len(body) < MIN_BYTES:
        return resp
    resp.set_data(gzip.compress(body, 6))
    resp.headers['Content-Encoding'] = 'gzip'
    resp.headers.pop('Accept-Ranges', None)
    etag, _ = resp.get_etag()
    if etag:
        resp.set_etag(etag, weak=True)       # байты другие, содержимое то же; 304 продолжает работать
    return resp


def enable_gzip(app):
    app.after_request(_compress)
