"""П1/П2 при ничьей — проигрыш, а не возврат; старые записи push исправляются."""
from botcore.autobet import determine_bet_result, repair_1x2_pushes


def test_draw_is_loss_for_win_bets():
    assert determine_bet_result('П2 📉', 3, 3) == 'loss'
    assert determine_bet_result('П1', 0, 0) == 'loss'
    assert determine_bet_result('П1 📈', 2, 1) == 'win'
    assert determine_bet_result('П2', 0, 1) == 'win'


def test_repair_old_pushes():
    recs = [
        {'bet': 'П2 📉', 'result': 'push', 'profit': 0, 'stake': 15.0, 'home_goals': 3, 'away_goals': 3},
        {'bet': 'ТБ 2.0', 'result': 'push', 'profit': 0, 'stake': 10.0, 'home_goals': 1, 'away_goals': 1},
        {'bet': 'П1', 'result': 'win', 'profit': 5, 'stake': 10.0, 'home_goals': 2, 'away_goals': 0},
    ]
    assert repair_1x2_pushes(recs, 'bet') == 1
    assert recs[0]['result'] == 'loss' and recs[0]['profit'] == -15.0
    assert recs[1]['result'] == 'push'
    assert repair_1x2_pushes(recs, 'bet') == 0
