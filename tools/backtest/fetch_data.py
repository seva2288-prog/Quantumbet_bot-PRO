# -*- coding: utf-8 -*-
"""
Скачивает архивы football-data.co.uk: результаты матчей и коэффициенты
Pinnacle (до матча и закрытия) для бэктеста.

    python -m tools.backtest.fetch_data --out data/backtest --seasons 1819 2425
"""
import argparse
import os
import time

import requests

BASE = 'https://www.football-data.co.uk/mmz4281/{season}/{league}.csv'
LEAGUES = ['E0', 'SP1', 'I1', 'D1', 'F1']   # АПЛ, Ла Лига, Серия А, Бундеслига, Лига 1


def season_codes(first, last):
    a, b = int(first[:2]), int(last[:2])
    return [f'{y:02d}{y + 1:02d}' for y in range(a, b + 1)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='data/backtest')
    ap.add_argument('--seasons', nargs=2, default=['1819', '2425'], metavar=('FIRST', 'LAST'))
    ap.add_argument('--leagues', nargs='+', default=LEAGUES)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, '.gitignore'), 'w') as fh:
        fh.write('*\n')   # данные не коммитим
    for season in season_codes(*args.seasons):
        for league in args.leagues:
            path = os.path.join(args.out, f'{league}_{season}.csv')
            if os.path.exists(path) and os.path.getsize(path) > 0:
                continue
            r = requests.get(BASE.format(season=season, league=league), timeout=30)
            r.raise_for_status()
            with open(path, 'wb') as fh:
                fh.write(r.content)
            print(f'{path}: {len(r.content) // 1024} KB')
            time.sleep(0.5)


if __name__ == '__main__':
    main()
