# -*- coding: utf-8 -*-
"""Маршруты инструментов приложения: проверка кэфа, банкролл, CLV по неделям, разборы, сигнал 85'.
Все под /api/ — закрыты X-Admin-Token (botcore.common._require_admin_token)."""
from flask import jsonify, request

from botcore import app_tools
from botcore.common import app, logger

__all__ = ['api_odds_check', 'api_odds_check_fixtures', 'api_probable', 'api_bankroll', 'api_clv_weekly',
           'api_reviews', 'api_late85_signals']


def _int_arg(name, default, lo, hi):
    try:
        return max(lo, min(int(request.args.get(name, default)), hi))
    except (TypeError, ValueError):
        return default


@app.route('/api/odds_check/fixtures', methods=['GET'])
def api_odds_check_fixtures():
    try:
        return jsonify({'status': 'ok', 'fixtures': app_tools.upcoming_fixtures()})
    except Exception as e:
        logger.exception(f"odds_check fixtures: {e}")
        return jsonify({'status': 'error', 'error': str(e), 'fixtures': []}), 500


@app.route('/api/odds_check', methods=['GET', 'POST'])
def api_odds_check():
    src = (request.get_json(silent=True) or {}) if request.method == 'POST' else request.args
    fid = src.get('fixture_id')
    if not str(fid or '').isdigit():
        return jsonify({'status': 'error', 'error': 'выберите матч'}), 400
    try:
        res = app_tools.odds_check(int(fid), src.get('selection', ''), src.get('odds'))
    except Exception as e:
        logger.exception(f"odds_check: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
    if 'error' in res:
        return jsonify({'status': 'error', **res}), 400
    return jsonify({'status': 'ok', **res})


@app.route('/api/probable', methods=['GET'])
def api_probable():
    fid = request.args.get('fixture_id')
    if not str(fid or '').isdigit():
        return jsonify({'status': 'error', 'error': 'выберите матч'}), 400
    try:
        res = app_tools.probable_for_fixture(int(fid))
    except Exception as e:
        logger.exception(f"probable: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
    if 'error' in res:
        return jsonify({'status': 'error', **res}), 400
    return jsonify({'status': 'ok', **res})


@app.route('/api/bankroll', methods=['GET', 'POST'])
def api_bankroll():
    if request.method == 'POST':
        try:
            return jsonify({'status': 'ok', **app_tools.save_bankroll(request.get_json(silent=True) or {})})
        except ValueError as e:
            return jsonify({'status': 'error', 'error': str(e)}), 400
    return jsonify({'status': 'ok', **app_tools.get_bankroll()})


@app.route('/api/clv/weekly', methods=['GET'])
def api_clv_weekly():
    return jsonify({'status': 'ok', **app_tools.clv_weekly(_int_arg('weeks', 12, 1, 104))})


@app.route('/api/reviews', methods=['GET'])
def api_reviews():
    kind = request.args.get('kind') or None
    return jsonify({'status': 'ok', 'items': app_tools.list_reviews(_int_arg('limit', 50, 1, 500), kind)})


@app.route('/api/late85/signals', methods=['GET'])
def api_late85_signals():
    return jsonify({'status': 'ok', **app_tools.late85_signals(_int_arg('days', 2, 1, 30))})
