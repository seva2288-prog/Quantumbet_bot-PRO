# -*- coding: utf-8 -*-
"""
Воспроизведение текущего расчёта вероятностей бота на исторических данных.

Логика скопирована из:
  * botcore/football_api.py  get_form / get_head_to_head  (последние 5 матчей, 5 очных встреч)
  * botcore/strat_top.py     xG = (забивает хозяин + пропускает гость) / 2, HOME_ADVANTAGE
  * botcore/analysis.py      calculate_*_probability, ensemble_probability (движок 'heuristic')
  * botcore/common.py        calibrate_prob (корзины)

Не воспроизводится (нет исторических данных): прогноз API-Football (вес 0.15),
LLM-корректировка, травмы, погода, мотивация по таблице.
Копия нужна, чтобы бэктест не тянул Flask, Config и базу данных бота.
"""
import math
from collections import defaultdict, deque

HOME_ADVANTAGE = {'E0': 1.15, 'SP1': 1.12, 'D1': 1.18, 'I1': 1.10, 'F1': 1.13}

CALIBRATION_BY_BUCKET = {
    (0, 50): 1.00, (50, 65): 1.00, (65, 70): 1.00,
    (70, 75): 0.98, (75, 80): 0.90, (80, 85): 0.75,
    (85, 90): 0.65, (90, 100): 0.60,
}


def calibrate_prob(prob_pct):
    for (lo, hi), coef in CALIBRATION_BY_BUCKET.items():
        if lo <= prob_pct < hi:
            return prob_pct * coef
    return prob_pct


def _poisson(home_xg, away_xg):
    def pmf(avg, g):
        return math.exp(-avg) * avg ** g / math.factorial(g)
    hp = [pmf(home_xg, i) for i in range(6)]
    ap = [pmf(away_xg, i) for i in range(6)]
    p = defaultdict(float)
    for h in range(6):
        for a in range(6):
            v = hp[h] * ap[a]
            p['home_win' if h > a else ('away_win' if h < a else 'draw')] += v
            p['over25' if h + a > 2.5 else 'under25'] += v
    return p


def _analyze_form(form):
    wins = form.count('W')
    if not form:
        return 'average'
    if wins >= 4:
        return 'excellent'
    if wins >= 3:
        return 'good'
    if wins >= 2:
        return 'average'
    return 'poor'


def _form_prob(home_form, away_form):
    hq, aq = _analyze_form(home_form), _analyze_form(away_form)
    p = {'home_win': 0.35, 'away_win': 0.30, 'draw': 0.35, 'over25': 0.5, 'under25': 0.5}
    if hq == 'excellent' and aq == 'poor':
        p['home_win'] += 0.15
        p['away_win'] -= 0.10
    elif hq == 'poor' and aq == 'excellent':
        p['away_win'] += 0.15
        p['home_win'] -= 0.10
    return p


def _h2h_prob(h2h):
    # over25/under25 в боте у H2H не меняются (меняются только ключи over_2_5),
    # а strat_top читает именно over25 — поэтому здесь всегда 0.5.
    p = {'home_win': 0.33, 'away_win': 0.33, 'draw': 0.34, 'over25': 0.5, 'under25': 0.5}
    n = len(h2h)
    if n:
        # как в football_api.get_head_to_head: «home_wins» = победы хозяев той встречи,
        # а не текущей домашней команды
        hw = sum(1 for hs, as_ in h2h if hs > as_)
        aw = sum(1 for hs, as_ in h2h if hs < as_)
        dr = n - hw - aw
        p['home_win'] = hw / n * 0.5 + 0.25
        p['away_win'] = aw / n * 0.5 + 0.25
        p['draw'] = dr / n * 0.5 + 0.25
    return p


class BotBaseline:
    """Идёт по матчам в хронологическом порядке; predict() перед update()."""

    def __init__(self, league):
        self.home_adv = HOME_ADVANTAGE.get(league, 1.10)
        self.last5 = defaultdict(lambda: deque(maxlen=5))   # (забил, пропустил)
        self.h2h = defaultdict(lambda: deque(maxlen=5))     # (голы хозяев, голы гостей)

    def predict(self, home, away):
        hf, af = self.last5[home], self.last5[away]
        if hf:
            hga = sum(s for s, _ in hf) / len(hf)
            hca = sum(c for _, c in hf) / len(hf)
        else:
            hga, hca = 1.2, 1.0
        if af:
            aga = sum(s for s, _ in af) / len(af)
            aca = sum(c for _, c in af) / len(af)
        else:
            aga, aca = 1.0, 1.2
        home_xg = (hga + aca) / 2 * self.home_adv
        away_xg = (aga + hca) / 2 / self.home_adv
        # get_form отдаёт последние матчи от новых к старым
        form = lambda q: ''.join('W' if s > c else ('D' if s == c else 'L') for s, c in reversed(q))

        po = _poisson(max(home_xg, 0.05), max(away_xg, 0.05))
        fo = _form_prob(form(hf), form(af))
        hh = _h2h_prob(self.h2h[frozenset((home, away))])
        final = {k: po[k] * 0.5 + fo[k] * 0.3 + hh[k] * 0.2
                 for k in ('home_win', 'draw', 'away_win', 'over25', 'under25')}
        s = final['home_win'] + final['draw'] + final['away_win']
        for k in ('home_win', 'draw', 'away_win'):
            final[k] /= s
        return {
            'home': final['home_win'], 'draw': final['draw'], 'away': final['away_win'],
            'over_2_5': final['over25'], 'under_2_5': final['under25'],
        }

    def update(self, home, away, hg, ag):
        self.last5[home].append((hg, ag))
        self.last5[away].append((ag, hg))
        self.h2h[frozenset((home, away))].append((hg, ag))
