# -*- coding: utf-8 -*-
"""
Модель Dixon–Coles (1997) для прогноза счёта футбольного матча.

Отличия от текущего расчёта «xG = (забил хозяин + пропустил гость) / 2»:
  * у каждой команды своя сила атаки и обороны, оценённые по всем матчам лиги
    одновременно — победа над лидером весит больше, чем над аутсайдером;
  * старые матчи весят меньше (экспоненциальное затухание, xi в 1/день);
  * своё преимущество своего поля для каждой лиги (оценивается из данных);
  * поправка rho на частоту низких счетов 0:0, 1:0, 0:1, 1:1;
  * L2-регуляризация силы команд — устойчивость для новичков лиги.

Модуль не зависит от остального бота: только numpy и scipy.

Пример:
    model = DixonColes().fit(home, away, home_goals, away_goals, days_ago)
    probs = model.predict('Arsenal', 'Chelsea')
    probs['home'], probs['draw'], probs['away'], probs['over_2_5'], probs['btts_yes']
"""
import math

import numpy as np
from scipy.optimize import minimize
from scipy.stats import poisson

DEFAULT_XI = 0.0019      # затухание: вес матча годичной давности ≈ 0.5
DEFAULT_L2 = 3.0         # регуляризация силы атаки/обороны (подобрано на сезонах 19/20–21/22)
MAX_GOALS = 10


class DixonColes:
    def __init__(self, xi=DEFAULT_XI, l2=DEFAULT_L2, max_goals=MAX_GOALS,
                 unknown_strength=(-0.2, -0.2)):
        # unknown_strength: (атака, оборона) для команды без истории в лиге —
        # обычно это новичок из низшего дивизиона, поэтому ниже среднего.
        self.unknown_strength = unknown_strength
        self.xi = xi
        self.l2 = l2
        self.max_goals = max_goals
        self.teams = {}
        self.params = None

    # ------------------------------------------------------------------
    # Обучение
    # ------------------------------------------------------------------
    def fit(self, home, away, home_goals, away_goals, days_ago=None):
        """home/away — названия команд, *_goals — голы, days_ago — давность матча в днях."""
        names = sorted(set(home) | set(away))
        self.teams = {t: i for i, t in enumerate(names)}
        T = len(names)
        hi = np.array([self.teams[t] for t in home])
        ai = np.array([self.teams[t] for t in away])
        x = np.asarray(home_goals, dtype=float)
        y = np.asarray(away_goals, dtype=float)
        if days_ago is None:
            w = np.ones_like(x)
        else:
            w = np.exp(-self.xi * np.asarray(days_ago, dtype=float))

        m00 = (x == 0) & (y == 0)
        m01 = (x == 0) & (y == 1)
        m10 = (x == 1) & (y == 0)
        m11 = (x == 1) & (y == 1)
        l2 = self.l2

        def nll(p):
            mu, home_adv, rho = p[0], p[1], p[2]
            att, dfn = p[3:3 + T], p[3 + T:]
            eta_l = mu + home_adv + att[hi] - dfn[ai]
            eta_m = mu + att[ai] - dfn[hi]
            lam, mmu = np.exp(eta_l), np.exp(eta_m)

            tau = np.ones_like(lam)
            tau[m00] = 1 - lam[m00] * mmu[m00] * rho
            tau[m01] = 1 + lam[m01] * rho
            tau[m10] = 1 + mmu[m10] * rho
            tau[m11] = 1 - rho
            if np.any(tau <= 1e-10):
                return 1e10, np.zeros_like(p)

            ll = w * (np.log(tau) + x * eta_l - lam + y * eta_m - mmu)
            f = -ll.sum() + l2 * (att @ att + dfn @ dfn)

            g_l = x - lam
            g_m = y - mmu
            g_rho = np.zeros_like(lam)
            g_l[m00] += -lam[m00] * mmu[m00] * rho / tau[m00]
            g_m[m00] += -lam[m00] * mmu[m00] * rho / tau[m00]
            g_rho[m00] = -lam[m00] * mmu[m00] / tau[m00]
            g_l[m01] += lam[m01] * rho / tau[m01]
            g_rho[m01] = lam[m01] / tau[m01]
            g_m[m10] += mmu[m10] * rho / tau[m10]
            g_rho[m10] = mmu[m10] / tau[m10]
            g_rho[m11] = -1 / tau[m11]
            g_l *= w
            g_m *= w
            g_rho *= w

            g_att = np.zeros(T)
            g_def = np.zeros(T)
            np.add.at(g_att, hi, g_l)
            np.add.at(g_att, ai, g_m)
            np.add.at(g_def, ai, -g_l)
            np.add.at(g_def, hi, -g_m)
            grad = np.concatenate([
                [g_l.sum() + g_m.sum(), g_l.sum(), g_rho.sum()],
                g_att, g_def,
            ])
            return f, -grad + np.concatenate([[0, 0, 0], 2 * l2 * att, 2 * l2 * dfn])

        p0 = np.zeros(3 + 2 * T)
        p0[0] = math.log(max((x.mean() + y.mean()) / 2, 0.1))
        p0[1] = 0.25
        bounds = [(None, None), (None, None), (-0.3, 0.3)] + [(None, None)] * (2 * T)
        res = minimize(nll, p0, jac=True, method='L-BFGS-B', bounds=bounds)
        self.params = res.x
        self.converged = bool(res.success)
        return self

    # ------------------------------------------------------------------
    # Прогноз
    # ------------------------------------------------------------------
    @property
    def home_advantage(self):
        return float(math.exp(self.params[1]))

    @property
    def rho(self):
        return float(self.params[2])

    def knows(self, team):
        return team in self.teams

    def expected_goals(self, home, away):
        T = len(self.teams)
        mu, h = self.params[0], self.params[1]
        att, dfn = self.params[3:3 + T], self.params[3 + T:]
        i = self.teams.get(home)
        j = self.teams.get(away)
        ua, ud = self.unknown_strength
        a_i = att[i] if i is not None else ua
        d_i = dfn[i] if i is not None else ud
        a_j = att[j] if j is not None else ua
        d_j = dfn[j] if j is not None else ud
        return math.exp(mu + h + a_i - d_j), math.exp(mu + a_j - d_i)

    def score_matrix(self, home, away):
        lam, mu = self.expected_goals(home, away)
        g = np.arange(self.max_goals + 1)
        m = np.outer(poisson.pmf(g, lam), poisson.pmf(g, mu))
        rho = self.rho
        m[0, 0] *= 1 - lam * mu * rho
        m[0, 1] *= 1 + lam * rho
        m[1, 0] *= 1 + mu * rho
        m[1, 1] *= 1 - rho
        return m / m.sum()

    def predict(self, home, away):
        m = self.score_matrix(home, away)
        lam, mu = self.expected_goals(home, away)
        g = np.arange(self.max_goals + 1)
        total = g[:, None] + g[None, :]
        out = {
            'home': float(np.tril(m, -1).sum()),
            'draw': float(np.trace(m)),
            'away': float(np.triu(m, 1).sum()),
            'home_xg': round(lam, 3),
            'away_xg': round(mu, 3),
            'btts_yes': float(m[1:, 1:].sum()),
        }
        for line in (1.5, 2.5, 3.5):
            key = str(line).replace('.', '_')
            over = float(m[total > line].sum())
            out[f'over_{key}'] = over
            out[f'under_{key}'] = 1 - over
        out['1X'] = out['home'] + out['draw']
        out['X2'] = out['away'] + out['draw']
        idx = np.dstack(np.unravel_index(np.argsort(-m, axis=None)[:5], m.shape))[0]
        out['top_scores'] = [(f'{a}-{b}', round(float(m[a, b]), 4)) for a, b in idx]
        return out
