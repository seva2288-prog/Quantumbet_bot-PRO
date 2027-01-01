# -*- coding: utf-8 -*-
"""Маршруты инструментов приложения: проверка кэфа, банкролл, CLV по неделям, разборы, сигнал 85'.
Все под /api/ — закрыты X-Admin-Token (botcore.common._require_admin_token)."""
from flask import jsonify, request

from botcore import app_tools, week_matches
from botcore.common import app, logger

__all__ = ['api_odds_check', 'api_odds_check_fixtures', 'api_probable', 'api_bankroll', 'api_clv_weekly',
           'api_reviews', 'api_late85_signals', 'api_line_history', 'api_line_alerts', 'api_lineups',
           'api_lineups_recent', 'api_line_sparks', 'api_team_logos', 'api_best_odds', 'api_my_bets', 'api_my_bet_item', 'api_my_bets_limits', 'api_paper', 'api_cards_paper', 'api_var_bets', 'api_phantom_score',
           'api_strategies', 'api_week_matches', 'api_other_matches', 'api_other_match', 'api_other_live']


def _int_arg(name, default, lo, hi):
    try:
        return max(lo, min(int(request.args.get(name, default)), hi))
    except (TypeError, ValueError):
        return default


@app.route('/api/week_matches', methods=['GET'])
def api_week_matches():
    """Матчи лиг бота по дням: back прошедших дней + сегодня + days вперёд (лента дат в приложении)."""
    try:
        return jsonify({'status': 'ok', **week_matches.week_view(back=_int_arg('back', 0, 0, 7),
                                                                 ahead=_int_arg('days', 7, 0, 7))})
    except Exception as e:
        logger.exception(f"week_matches: {e}")
        return jsonify({'status': 'error', 'error': str(e), 'dates': [], 'matches': []}), 500


@app.route('/api/other_matches', methods=['GET'])
def api_other_matches():
    """Матчи на сегодня не из лиг бота (кнопка «Другие лиги» во вкладке «Лайв»)."""
    from botcore import other_matches
    try:
        res = other_matches.today()
    except Exception as e:
        logger.exception(f"other_matches: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
    if res is None:
        return jsonify({'status': 'error', 'error': 'API-Football не ответил, попробуйте ещё раз'}), 502
    return jsonify({'status': 'ok', **res})


@app.route('/api/other_live', methods=['GET'])
def api_other_live():
    """Идущие матчи других лиг карточками для вкладки «Лайв»."""
    from botcore import other_matches
    try:
        res = other_matches.live_cards()
    except Exception as e:
        logger.exception(f"other_live: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
    if res is None:
        return jsonify({'status': 'error', 'error': 'API-Football не ответил'}), 502
    return jsonify({'status': 'ok', **res})


@app.route('/api/other_match', methods=['GET'])
def api_other_match():
    """Карточка матча другой лиги: события с VAR, статистика, мои ставки, лайв-дополнения."""
    from botcore import other_matches
    fid = _fid_arg()
    if fid is None:
        return jsonify({'status': 'error', 'error': 'выберите матч'}), 400
    try:
        res = other_matches.match_card(fid)
    except Exception as e:
        logger.exception(f"other_match {fid}: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
    if res is None:
        return jsonify({'status': 'error', 'error': 'матча нет в списке на сегодня'}), 404
    return jsonify({'status': 'ok', 'match': res})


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


def _fid_arg():
    fid = request.args.get('fixture_id')
    return int(fid) if str(fid or '').isdigit() else None


# ------------------------------------------------------------
# движение линии Pinnacle
# ------------------------------------------------------------
@app.route('/api/line/history', methods=['GET'])
def api_line_history():
    from botcore import line_watch
    fid = _fid_arg()
    if fid is None:
        return jsonify({'status': 'error', 'error': 'выберите матч'}), 400
    return jsonify({'status': 'ok', **line_watch.history(fid)})


@app.route('/api/line/sparks', methods=['GET'])
def api_line_sparks():
    """Мини-графики линии Pinnacle для карточек матчей (все матчи из истории линии разом)."""
    from botcore import line_watch
    return jsonify({'status': 'ok', 'sparks': line_watch.sparks()})


@app.route('/api/team_logos', methods=['GET'])
def api_team_logos():
    """Название команды/лиги -> ID API-Football для эмблем (media.api-sports.io)."""
    from botcore import team_logos
    return jsonify({'status': 'ok', **team_logos.load()})


@app.route('/api/line/alerts', methods=['GET'])
def api_line_alerts():
    from botcore import line_watch
    return jsonify({'status': 'ok', 'threshold': line_watch.drop_pct(),
                    'alerts': line_watch.recent_alerts(_int_arg('days', 2, 1, 14))})


# ------------------------------------------------------------
# составы
# ------------------------------------------------------------
@app.route('/api/lineups', methods=['GET'])
def api_lineups():
    from botcore import app_extra, lineups
    fid = _fid_arg()
    if fid is None:
        return jsonify({'status': 'error', 'error': 'выберите матч'}), 400
    try:
        rep = lineups.lineup_report(fid)
    except Exception as e:
        logger.exception(f"lineups {fid}: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
    return jsonify({'status': 'ok', **rep, 'picks': app_extra.lineup_picks(fid)})


@app.route('/api/lineups/recent', methods=['GET'])
def api_lineups_recent():
    from botcore import app_extra
    return jsonify({'status': 'ok', 'items': app_extra.lineup_matches(_int_arg('limit', 40, 1, 300))})


# ------------------------------------------------------------
# лучший кэф по конторам
# ------------------------------------------------------------
@app.route('/api/best_odds', methods=['GET'])
def api_best_odds():
    from botcore import app_extra
    fid = _fid_arg()
    if fid is None:
        return jsonify({'status': 'error', 'error': 'выберите матч'}), 400
    try:
        # rows: сколько контор на исход (лестница цен в карточке просит все, до 25)
        res = app_extra.best_odds_for_fixture(fid, rows=_int_arg('rows', app_extra.ROWS_PER_SELECTION, 1, 25))
    except Exception as e:
        logger.exception(f"best_odds {fid}: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
    if 'error' in res:
        return jsonify({'status': 'error', **res}), 400
    return jsonify({'status': 'ok', **res})


# ------------------------------------------------------------
# мои ставки
# ------------------------------------------------------------
@app.route('/api/my_bets', methods=['GET', 'POST'])
def api_my_bets():
    from botcore import my_bets
    if request.method == 'POST':
        try:
            bet = my_bets.add_bet(request.get_json(silent=True) or {})
        except ValueError as e:
            return jsonify({'status': 'error', 'error': str(e)}), 400
        return jsonify({'status': 'ok', 'bet': bet})
    rows = my_bets.list_bets(_int_arg('limit', 200, 1, 5000))
    return jsonify({'status': 'ok', 'bets': rows, 'summary': my_bets.summary()})


@app.route('/api/my_bets/limits', methods=['GET', 'POST'])
def api_my_bets_limits():
    """Дневной лимит: POST {stake, loss} (пусто выключает), в ответе расход за сегодня и остаток."""
    from botcore import bet_limits
    if request.method == 'POST':
        try:
            bet_limits.save_limits(request.get_json(silent=True) or {})
        except ValueError as e:
            return jsonify({'status': 'error', 'error': str(e)}), 400
    return jsonify({'status': 'ok', **bet_limits.status()})


@app.route('/api/my_bets/<int:bet_id>', methods=['POST', 'DELETE'])
def api_my_bet_item(bet_id):
    from botcore import my_bets
    if request.method == 'DELETE':
        return jsonify({'status': 'ok', 'deleted': my_bets.delete_bet(bet_id)})
    try:
        bet = my_bets.set_result(bet_id, (request.get_json(silent=True) or {}).get('result'))
    except ValueError as e:
        return jsonify({'status': 'error', 'error': str(e)}), 400
    return jsonify({'status': 'ok', 'bet': bet})


# ------------------------------------------------------------
# бумажные стратегии
# ------------------------------------------------------------
@app.route('/api/live_probable/paper', methods=['GET'])
def api_live_probable_paper():
    from botcore import live_probable
    days = _int_arg('days', 30, 1, 365)
    return jsonify({'status': 'ok', **live_probable.paper_report(days),
                    'experiment': live_probable.paper_report(days, exp='exp_dz2'),
                    'experiment_new': live_probable.paper_report(days, exp='exp_new')})


@app.route('/api/live_probable/live71', methods=['GET'])
def api_live_probable_live71():
    """Бумага «71–85'»: новые лайв-сигналы конца матча, одна ставка на матч. other — экспериментальные лиги."""
    from botcore import live_probable
    days = _int_arg('days', 365, 1, 730)
    return jsonify({'status': 'ok', **live_probable.live71_report(days),
                    'other': live_probable.live71_report(days, exp=True)})


@app.route('/api/live_probable/seen71', methods=['GET'])
def api_live_probable_seen71():
    """Почему по матчу не было ставки на 71–85': ?fixture=<id> (хранится 1–2 дня)."""
    from botcore import live_probable
    return jsonify({'status': 'ok', **live_probable.seen71(_int_arg('fixture', 0, 0, 10 ** 9))})


@app.route('/api/live_probable/ht2', methods=['GET'])
def api_live_probable_ht2():
    """Бумага «Камбэк фаворита»: хозяин-фаворит −2 в перерыве -> П1."""
    from botcore import live_probable
    return jsonify({'status': 'ok', **live_probable.ht2_report(_int_arg('days', 365, 1, 730))})


@app.route('/api/strategies', methods=['GET', 'POST'])
def api_strategies():
    """Автопереключение стратегий. POST: {enabled: bool} | {key, mode: real|paper|off} | {key, auto: true}."""
    from botcore import strategy_auto
    try:
        if request.method == 'POST':
            d = request.get_json(silent=True) or {}
            if isinstance(d.get('enabled'), bool):
                strategy_auto.set_auto(d['enabled'])
            elif d.get('auto') is True:
                strategy_auto.release(d.get('key'))
            else:
                strategy_auto.set_mode(d.get('key'), d.get('mode'))
        return jsonify({'status': 'ok', **strategy_auto.overview()})
    except ValueError as e:
        return jsonify({'status': 'error', 'error': str(e)}), 400
    except Exception as e:
        logger.exception(f"strategies: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500


@app.route('/api/paper', methods=['GET'])
def api_paper():
    from botcore import app_extra
    return jsonify({'status': 'ok', **app_extra.paper_summary(_int_arg('limit', 30, 1, 200))})


@app.route('/api/phantom_score', methods=['GET'])
def api_phantom_score():
    """«Лишний гол на табло»: отмена у А, потом гол Б — сигналы и итоги (botcore/phantom_score.py)."""
    from botcore import phantom_score
    rep = phantom_score.build_report(_int_arg('days', 60, 1, 365))
    rep['text'] = phantom_score.format_report(rep)
    return jsonify({'status': 'ok', **rep})


@app.route('/api/var_bets', methods=['GET'])
def api_var_bets():
    """Бумажные ставки ТБ/ТМ после отмены гола в 1-м тайме (botcore/var_bets.py)."""
    from botcore import var_bets
    rep = var_bets.build_report(_int_arg('days', 60, 1, 365))
    rep['text'] = var_bets.format_report(rep)
    return jsonify({'status': 'ok', **rep})


@app.route('/api/cards_paper', methods=['GET'])
def api_cards_paper():
    """Бумажная стратегия «Карточки»: итоги, последние ставки и разобранные матчи."""
    from botcore import cards_paper
    try:
        if request.args.get('map'):
            return jsonify({'status': 'ok', 'map': {str(k): v for k, v in cards_paper.recent_map().items()}})
        fid = request.args.get('fixture_id', '')
        if fid:
            if not fid.isdigit():
                return jsonify({'status': 'error', 'error': 'fixture_id'}), 400
            return jsonify({'status': 'ok', 'cards': cards_paper.by_fixture([int(fid)]).get(int(fid))})
        return jsonify({'status': 'ok', **cards_paper.recent(_int_arg('limit', 50, 1, 500))})
    except Exception as e:
        logger.exception(f"cards_paper: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500
