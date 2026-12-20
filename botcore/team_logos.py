# -*- coding: utf-8 -*-
"""
Эмблемы команд и лиг для приложения.

Карточки ставок хранят только названия команд, а картинки API-Football лежат по ID:
    https://media.api-sports.io/football/teams/{id}.png
    https://media.api-sports.io/football/leagues/{id}.png
Картинки с media.api-sports.io не расходуют лимит запросов.

Поэтому запоминаем «название -> ID» из ответов /fixtures, которые бот и так получает
(дневной батч Live, список ближайших матчей), только для лиг приложения, чтобы файл был маленьким.
Файл: data/team_logos.json = {'teams': {name: id}, 'leagues': {name: id}}.
"""
import json
import os
from threading import Lock

from botcore.common import DATA_DIR, logger

FILE = 'team_logos.json'
_lock = Lock()
_path = None
_cache = None


def set_path(p):
    """Тесты подставляют временный файл."""
    global _path, _cache
    _path, _cache = p, None


def _file():
    return _path or os.path.join(DATA_DIR, FILE)


def load():
    global _cache
    if _cache is None:
        try:
            with open(_file(), encoding='utf-8') as f:
                d = json.load(f)
        except Exception:
            d = {}
        _cache = {'teams': dict(d.get('teams') or {}), 'leagues': dict(d.get('leagues') or {})}
    return _cache


def remember(fixtures, league_ids=None):
    """fixtures — элементы ответа API-Football /fixtures. -> число новых названий."""
    if league_ids is None:
        from botcore.lm_helpers import _app_league_ids
        league_ids = _app_league_ids()
    league_ids = set(league_ids or ())
    with _lock:
        d = load()
        added = 0
        for f in fixtures or []:
            lg = f.get('league') or {}
            if league_ids and lg.get('id') not in league_ids:
                continue
            pairs = [(d['leagues'], lg)] + [(d['teams'], t or {}) for t in (f.get('teams') or {}).values()]
            for target, obj in pairs:
                name, oid = obj.get('name'), obj.get('id')
                if name and isinstance(oid, int) and target.get(name) != oid:
                    target[name] = oid
                    added += 1
        if added:
            try:
                tmp = _file() + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as fh:
                    json.dump(d, fh, ensure_ascii=False)
                os.replace(tmp, _file())
            except Exception as e:
                logger.warning(f"team_logos save: {e}")
        return added


def safe_remember(fixtures, league_ids=None):
    """Для мест, где эмблемы — побочная польза: ошибка не должна ломать основную работу."""
    try:
        return remember(fixtures, league_ids)
    except Exception as e:
        logger.debug(f"team_logos: {e}")
        return 0
