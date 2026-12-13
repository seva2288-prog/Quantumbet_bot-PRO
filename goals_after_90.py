# -*- coding: utf-8 -*-
"""
Голы после 90-й минуты в матчах, где было добавлено более 10 минут.
Запускать в Render Shell из папки ~/project/src:
    python3 goals_after_90.py
Скрипт читает fixture_id сыгранных ставок из autobets.json, запрашивает события
каждого матча (/fixtures/events) и выводит статистику. Один запрос на матч.
"""
import json
import os
import sys
from collections import defaultdict

from botcore.common import DATA_DIR
from botcore.football_api import football_api

MIN_ADDED = 10          # порог добавленного времени, минут
LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 400   # сколько матчей максимум

with open(os.path.join(DATA_DIR, 'autobets.json'), encoding='utf-8') as fh:
    bets = json.load(fh)

fixtures = {}
for b in bets:
    fid = b.get('fixture_id')
    if fid and b.get('result') and fid not in fixtures:
        fixtures[str(fid)] = b.get('match_time', '')
fixtures = dict(list(fixtures.items())[:LIMIT])
print(f"матчей к проверке: {len(fixtures)}")

stats = {'matches': 0, 'long_added': 0, 'goals_after_90_all': 0,
         'goals_after_90_long': 0, 'no_events': 0}
details = []

for fid, mt in fixtures.items():
    data = football_api._make_request('/fixtures/events', {'fixture': fid})
    events = (data or {}).get('response') or []
    if not events:
        stats['no_events'] += 1
        continue
    stats['matches'] += 1

    # добавленное время: API отдаёт события как elapsed=90, extra=N (N минут сверх 90)
    max_extra = 0
    late_goals = []
    for ev in events:
        t = ev.get('time') or {}
        el = t.get('elapsed') or 0
        ex = t.get('extra') or 0
        if el == 90 and ex:
            max_extra = max(max_extra, ex)
        elif el > 90:
            max_extra = max(max_extra, el - 90)
        if ev.get('type') == 'Goal' and (el > 90 or (el == 90 and ex)):
            late_goals.append(f"{el}+{ex}" if ex else f"{el}")

    long_added = max_extra >= MIN_ADDED
    if long_added:
        stats['long_added'] += 1
    if late_goals:
        stats['goals_after_90_all'] += 1
        if long_added:
            stats['goals_after_90_long'] += 1
    details.append((fid, mt, max_extra, late_goals))

print("\nИтог:")
for k, v in stats.items():
    print(f"  {k}: {v}")

print("\nМатчи с голами после 90 минуты (добавлено минут по событиям, голы):")
for fid, mt, extra, goals in details:
    if goals:
        flag = 'ДА' if extra >= MIN_ADDED else 'нет'
        print(f"  {mt} fid={fid} добавлено>={extra} (>{MIN_ADDED}: {flag}) голы: {', '.join(goals)}")

base = stats['long_added']
if base:
    share = 100 * stats['goals_after_90_long'] / base
    print(f"\nДоля матчей с голом после 90' среди матчей с добавленным временем >{MIN_ADDED}: {share:.1f}% ({stats['goals_after_90_long']} из {base})")
print("\nОграничение: добавленное время оценивается по последним событиям матча (минимальная оценка).")
