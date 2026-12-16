# -*- coding: utf-8 -*-
"""
Бэктест прогнозов на исторических матчах без заглядывания в будущее.

Для каждой лиги матчи идут по неделям: модель Dixon–Coles переобучается
только на матчах, сыгранных ДО этой недели, и прогнозирует матчи недели.
Тот же порядок для воспроизведённой модели бота (tools/backtest/bot_baseline.py).

Сравниваются:
  bot      — текущий расчёт бота (Пуассон по 5 матчам + форма + H2H)
  dc       — Dixon–Coles (botcore/dixon_coles.py)
  market   — коэффициенты Pinnacle до матча без маржи
  dc+mkt   — смесь Dixon–Coles и рынка (вес подбирается на «обучающих» сезонах)

Метрики: log-loss и Brier для 1X2 и ТБ/ТМ 2.5 (меньше — лучше), доля угаданных
исходов; ставки — по коэффициентам Pinnacle до матча, ROI при плоской ставке и
CLV относительно закрытия Pinnacle без маржи.

    python -m tools.backtest.fetch_data --out data/backtest
    python -m tools.backtest.run_backtest --data data/backtest
"""
import argparse
import glob
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from botcore.dixon_coles import DixonColes  # noqa: E402
from tools.backtest.bot_baseline import BotBaseline, calibrate_prob  # noqa: E402

COLS = ['Date', 'HomeTeam', 'AwayTeam', 'FTHG', 'FTAG',
        'PSH', 'PSD', 'PSA', 'PSCH', 'PSCD', 'PSCA',
        'P>2.5', 'P<2.5', 'PC>2.5', 'PC<2.5',
        'B365H', 'B365D', 'B365A', 'BWH', 'BWD', 'BWA', 'WHH', 'WHD', 'WHA',
        'MaxH', 'MaxD', 'MaxA', 'B365>2.5', 'B365<2.5', 'Max>2.5', 'Max<2.5']
SOFT_BOOKS = {'Bet365': 'B365', 'BetWin': 'BW', 'WilliamHill': 'WH'}
OUTCOMES = ['home', 'draw', 'away']


def load(data_dir):
    frames = []
    for path in sorted(glob.glob(os.path.join(data_dir, '*_*.csv'))):
        league, season = os.path.basename(path)[:-4].split('_')
        df = pd.read_csv(path, encoding='latin-1', on_bad_lines='skip')
        df = df[[c for c in COLS if c in df.columns]].copy()
        for c in COLS:
            if c not in df.columns:
                df[c] = np.nan
        df['league'], df['season'] = league, season
        frames.append(df)
    df = pd.concat(frames, ignore_index=True).dropna(subset=['HomeTeam', 'FTHG', 'FTAG'])
    df['Date'] = pd.to_datetime(df['Date'], dayfirst=True, format='mixed')
    odds_cols = [c for c in COLS[5:]]
    df[odds_cols] = df[odds_cols].apply(pd.to_numeric, errors='coerce')
    df[odds_cols] = df[odds_cols].where(df[odds_cols] > 1.0)
    df['FTHG'] = df['FTHG'].astype(int)
    df['FTAG'] = df['FTAG'].astype(int)
    return df.sort_values(['league', 'Date']).reset_index(drop=True)


def devig(*odds):
    inv = np.array([1 / o for o in odds])
    return inv / inv.sum()


def _books(m):
    """Коэффициенты матча в формате all_bookmakers, как их отдаёт FootballAPI._extract_best_odds."""
    def g(c):
        v = m.get(c)
        return float(v) if v is not None and not pd.isna(v) else 0.0
    books = {'Pinnacle': {'home': g('PSH'), 'draw': g('PSD'), 'away': g('PSA'),
                          'over25': g('P>2.5'), 'under25': g('P<2.5')}}
    for name, pre in SOFT_BOOKS.items():
        books[name] = {'home': g(pre + 'H'), 'draw': g(pre + 'D'), 'away': g(pre + 'A'),
                       'over25': g('B365>2.5') if pre == 'B365' else 0.0,
                       'under25': g('B365<2.5') if pre == 'B365' else 0.0}
    books['Max'] = {'home': g('MaxH'), 'draw': g('MaxD'), 'away': g('MaxA'),
                    'over25': g('Max>2.5'), 'under25': g('Max<2.5')}
    return books


def simulate_market(p, min_prob=0.0, with_max=True):
    """Стратегия бота в рыночном режиме (botcore/market.py) на исторических коэффициентах."""
    from botcore.market import pick_best_bet, devig
    rows = []
    for _, r in p.iterrows():
        books = {k: v for k, v in r.books.items() if with_max or k != 'Max'}
        bet = pick_best_bet({'all_bookmakers': books}, min_prob=min_prob)
        if not bet or bet['label'] not in ('П1', 'X', 'П2', 'ТБ 2.5', 'ТМ 2.5'):
            continue
        k = {'П1': 'home', 'X': 'draw', 'П2': 'away', 'ТБ 2.5': 'over_2_5', 'ТМ 2.5': 'under_2_5'}[bet['label']]
        if k in OUTCOMES:
            won = r.res == OUTCOMES.index(k)
            close = None
            if r.get('_close_odds') is not None:
                close = devig(r['_close_odds'])[OUTCOMES.index(k)]
        else:
            won = (r.over == 1) == (k == 'over_2_5')
            close = None
            if r.get('_close_ou') is not None:
                close = devig(r['_close_ou'])[0 if k == 'over_2_5' else 1]
        rows.append({'won': won, 'profit': bet['odds'] - 1 if won else -1.0,
                     'clv': bet['odds'] * close - 1 if close else np.nan})
    b = pd.DataFrame(rows)
    if b.empty:
        return {'bets': 0, 'hit': np.nan, 'roi': np.nan, 'clv': np.nan}
    return {'bets': len(b), 'hit': b.won.mean(), 'roi': b.profit.mean(), 'clv': b.clv.mean()}


def predict_all(df, xi, window_days=3 * 365, min_train=150):
    rows = []
    for league, g in df.groupby('league'):
        g = g.reset_index(drop=True)
        bot = BotBaseline(league)
        week = g['Date'].dt.to_period('W')
        for _, wk in g.groupby(week, sort=True):
            start = wk['Date'].min()
            past = g[(g['Date'] < start) & (g['Date'] >= start - pd.Timedelta(days=window_days))]
            dc = None
            if len(past) >= min_train:
                dc = DixonColes(xi=xi).fit(past.HomeTeam.values, past.AwayTeam.values,
                                           past.FTHG.values, past.FTAG.values,
                                           (start - past['Date']).dt.days.values)
            for _, m in wk.iterrows():
                r = {'league': league, 'season': m.season, 'date': m.Date,
                     'home_team': m.HomeTeam, 'away_team': m.AwayTeam,
                     'hg': m.FTHG, 'ag': m.FTAG}
                b = bot.predict(m.HomeTeam, m.AwayTeam)
                for k in OUTCOMES + ['over_2_5']:
                    r[f'bot_{k}'] = b[k]
                if dc is not None:
                    p = dc.predict(m.HomeTeam, m.AwayTeam)
                    for k in OUTCOMES + ['over_2_5']:
                        r[f'dc_{k}'] = p[k]
                if m[['PSH', 'PSD', 'PSA']].notna().all():
                    r['odds_home'], r['odds_draw'], r['odds_away'] = m.PSH, m.PSD, m.PSA
                    r['mkt_home'], r['mkt_draw'], r['mkt_away'] = devig(m.PSH, m.PSD, m.PSA)
                r['books'] = _books(m)
                if m[['PSCH', 'PSCD', 'PSCA']].notna().all():
                    r['_close_odds'] = [m.PSCH, m.PSCD, m.PSCA]
                    r['close_home'], r['close_draw'], r['close_away'] = devig(m.PSCH, m.PSCD, m.PSCA)
                if m[['P>2.5', 'P<2.5']].notna().all():
                    r['odds_over_2_5'], r['odds_under_2_5'] = m['P>2.5'], m['P<2.5']
                    r['mkt_over_2_5'] = devig(m['P>2.5'], m['P<2.5'])[0]
                if m[['PC>2.5', 'PC<2.5']].notna().all():
                    r['_close_ou'] = [m['PC>2.5'], m['PC<2.5']]
                    r['close_over_2_5'] = devig(m['PC>2.5'], m['PC<2.5'])[0]
                rows.append(r)
            for _, m in wk.iterrows():
                bot.update(m.HomeTeam, m.AwayTeam, m.FTHG, m.FTAG)
    p = pd.DataFrame(rows)
    p['res'] = np.select([p.hg > p.ag, p.hg == p.ag], [0, 1], 2)
    p['over'] = (p.hg + p.ag > 2.5).astype(int)
    p['close_under_2_5'] = 1 - p['close_over_2_5']
    return p


def add_blend(p, w):
    for k in OUTCOMES + ['over_2_5']:
        p[f'blend_{k}'] = w * p[f'dc_{k}'] + (1 - w) * p[f'mkt_{k}']
    return p


def scores_1x2(p, model):
    P = np.clip(p[[f'{model}_{k}' for k in OUTCOMES]].values, 1e-6, 1)
    P = P / P.sum(1, keepdims=True)
    y = np.eye(3)[p.res.values]
    return {
        'logloss': float(-np.log((P * y).sum(1)).mean()),
        'brier': float(((P - y) ** 2).sum(1).mean()),
        'hit': float((P.argmax(1) == p.res.values).mean()),
    }


def scores_ou(p, model):
    q = np.clip(p[f'{model}_over_2_5'].values, 1e-6, 1 - 1e-6)
    y = p.over.values
    return {
        'logloss': float(-(y * np.log(q) + (1 - y) * np.log(1 - q)).mean()),
        'brier': float(((q - y) ** 2).mean()),
    }


def simulate_bets(p, model, min_ev, max_ev=None, calibrate=False):
    """Одна лучшая по EV ставка на матч среди 1X2 и ТБ/ТМ 2.5 по коэффициентам Pinnacle до матча."""
    bets = []
    for _, r in p.iterrows():
        cands = []
        for k in OUTCOMES + ['over_2_5', 'under_2_5']:
            odds = r.get(f'odds_{k}')
            if pd.isna(odds):
                continue
            prob = 1 - r[f'{model}_over_2_5'] if k == 'under_2_5' else r[f'{model}_{k}']
            if calibrate:
                prob = calibrate_prob(prob * 100) / 100
            cands.append((prob * odds - 1, k, odds))
        if not cands:
            continue
        ev, k, odds = max(cands)
        if ev < min_ev or (max_ev is not None and ev > max_ev):
            continue
        if k in OUTCOMES:
            won = r.res == OUTCOMES.index(k)
        else:
            won = (r.over == 1) == (k == 'over_2_5')
        close = r.get(f'close_{k}')
        bets.append({'market': k, 'odds': odds, 'won': won,
                     'profit': odds - 1 if won else -1.0,
                     'clv': odds * close - 1 if not pd.isna(close) else np.nan})
    b = pd.DataFrame(bets)
    if b.empty:
        return {'bets': 0, 'hit': np.nan, 'roi': np.nan, 'clv': np.nan}
    return {'bets': len(b), 'hit': b.won.mean(), 'roi': b.profit.mean(), 'clv': b.clv.mean()}


def bootstrap_roi_ci(p, model, min_ev, n=500, seed=0):
    rng = np.random.default_rng(seed)
    res = []
    idx = np.arange(len(p))
    for _ in range(n):
        s = simulate_bets(p.iloc[rng.choice(idx, len(idx))], model, min_ev)
        res.append(s['roi'])
    return np.nanpercentile(res, [5, 95])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='data/backtest')
    ap.add_argument('--xi', type=float, default=0.0019)
    ap.add_argument('--tune', nargs='+', default=['1920', '2021', '2122'],
                    help='сезоны для подбора веса смеси')
    ap.add_argument('--test', nargs='+', default=['2223', '2324', '2425'],
                    help='сезоны для итоговой оценки')
    ap.add_argument('--save', help='CSV с прогнозами по матчам')
    args = ap.parse_args()

    df = load(args.data)
    p = predict_all(df, args.xi)
    p = p.dropna(subset=['dc_home', 'mkt_home'])
    tune = p[p.season.isin(args.tune)].copy()
    test = p[p.season.isin(args.test)].copy()

    best_w, best_ll = 0.0, 9.9
    for w in np.linspace(0, 1, 21):
        ll = scores_1x2(add_blend(tune.copy(), w), 'blend')['logloss']
        if ll < best_ll:
            best_w, best_ll = w, ll
    add_blend(test, best_w)
    if args.save:
        add_blend(p, best_w).drop(columns=['books', '_close_odds', '_close_ou'],
                                  errors='ignore').to_csv(args.save, index=False)

    print(f'Матчей в тесте: {len(test)} (сезоны {", ".join(args.test)}), xi={args.xi}, '
          f'вес Dixon–Coles в смеси={best_w:.2f}\n')
    print('| Модель | 1X2 log-loss | 1X2 Brier | Угадано исходов | ТБ/ТМ 2.5 log-loss |')
    print('| --- | --- | --- | --- | --- |')
    names = {'bot': 'Текущий бот', 'dc': 'Dixon–Coles', 'blend': 'Dixon–Coles + рынок',
             'mkt': 'Рынок (Pinnacle)'}
    ou = test.dropna(subset=['mkt_over_2_5'])
    for m in ['bot', 'dc', 'blend', 'mkt']:
        s, o = scores_1x2(test, m), scores_ou(ou, m)
        print(f'| {names[m]} | {s["logloss"]:.4f} | {s["brier"]:.4f} | {s["hit"]:.1%} | {o["logloss"]:.4f} |')

    print('\n| Модель | Порог EV | Ставок | Выиграно | ROI | Средний CLV |')
    print('| --- | --- | --- | --- | --- | --- |')
    for m, cal in [('bot', True), ('dc', False)]:
        for thr in (0.02, 0.05, 0.08):
            s = simulate_bets(test, m, thr, calibrate=cal)
            print(f'| {names[m]} | {thr:.0%} | {s["bets"]} | {s["hit"]:.1%} | '
                  f'{s["roi"]:+.1%} | {s["clv"]:+.1%} |')

    print('\nРыночный режим (botcore/market.py): вероятность Pinnacle без маржи, '
          'лучший коэффициент среди букмекеров, перевес 2–15%.\n')
    print('| Букмекеры | Мин. вероятность | Ставок | Выиграно | ROI | Средний CLV |')
    print('| --- | --- | --- | --- | --- | --- |')
    for with_max, label in [(False, 'Bet365, BetWin, William Hill'), (True, '+ лучший по рынку (Max)')]:
        for mp in (0.0, 0.5):
            s = simulate_market(test, min_prob=mp, with_max=with_max)
            print(f'| {label} | {mp:.0%} | {s["bets"]} | {s["hit"]:.1%} | '
                  f'{s["roi"]:+.1%} | {s["clv"]:+.1%} |')


if __name__ == '__main__':
    main()
