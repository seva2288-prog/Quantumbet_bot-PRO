# -*- coding: utf-8 -*-
"""
Режим наблюдения: Poisson-модель силы команд по голам.
Только запись прогнозов в poisson_shadow.jsonl. На ставки не влияет.

Прогноз пишется до начала матча (по командам из ht_team_matches.json,
которые на момент прогноза не содержат будущих матчей — утечки нет).
После матча результат дописывается через shadow_settle().
"""
import os
import json
import math
import time
import threading
import logging

import numpy as np
from scipy.optimize import minimize
from scipy.stats import poisson

from botcore.common import DATA_DIR

logger = logging.getLogger(__name__)

_SHADOW_FILE = os.path.join(DATA_DIR, 'poisson_shadow.jsonl')
_LOCK = threading.Lock()
_LAM = 3.0               # регуляризация, подобрана на внутренней выборке
_REFIT_EVERY = 24 * 3600  # переобучать раз в сутки
_MODEL = {'ts': 0.0, 'params': None, 'idx': None, 'T': 0, 'H': 1.0}
_LOGGED = None           # множество fixture_id, уже записанных в файл


def _fit_model(rows, mrows, lam=_LAM):
    teams = sorted({r[2] for r in rows} | {r[3] for r in rows})
    idx = {t: i for i, t in enumerate(teams)}
    T = len(teams)
    ti = np.array([idx[r[2]] for r in rows])
    oi = np.array([idx[r[3]] for r in rows])
    gf = np.array([r[4] for r in rows], float)

    def f(x):
        mu, a, b = x[0], x[1:1 + T], x[1 + T:]
        eta = mu + a[ti] - b[oi]
        e = np.exp(eta)
        nll = np.sum(e - gf * eta) + lam * (np.sum(a * a) + np.sum(b * b))
        d = e - gf
        ga = np.zeros(T)
        np.add.at(ga, ti, d)
        gb = np.zeros(T)
        np.add.at(gb, oi, -d)
        grad = np.concatenate([[d.sum()], ga + 2 * lam * a, gb + 2 * lam * b])
        return nll, grad

    x0 = np.zeros(1 + 2 * T)
    x0[0] = math.log(max(np.mean(gf), 1e-6))
    res = minimize(f, x0, jac=True, method='L-BFGS-B')
    H = (np.mean([r[4] for r in mrows]) / max(np.mean([r[5] for r in mrows]), 1e-6)) if mrows else 1.0
    return res.x, idx, T, float(H)


_DEFAULT_H = 1.3          # отношение голов дома/в гостях, если ht_matches.json ещё не собран
_RETRY_AFTER_FAIL = 3600  # после неудачи не пробовать обучать на каждом матче


def _get_model():
    now = time.time()
    if _MODEL['params'] is not None and now - _MODEL['ts'] < _REFIT_EVERY:
        return _MODEL
    if _MODEL.get('failed_ts') and now - _MODEL['failed_ts'] < _RETRY_AFTER_FAIL:
        return None
    try:
        with open(os.path.join(DATA_DIR, 'ht_team_matches.json'), encoding='utf-8') as fh:
            rows = json.load(fh).get('rows', [])
        # ht_matches.json собирается только ручным обновлением вкладки «Таймы» —
        # без него берём типичное домашнее преимущество, а не падаем.
        try:
            with open(os.path.join(DATA_DIR, 'ht_matches.json'), encoding='utf-8') as fh:
                mrows = json.load(fh).get('rows', [])
        except (OSError, ValueError):
            mrows = []
        if len(rows) < 200:
            _MODEL['failed_ts'] = now
            return None
        params, idx, T, H = _fit_model(rows, mrows)
        if not mrows:
            H = _DEFAULT_H
        _MODEL.update({'ts': now, 'params': params, 'idx': idx, 'T': T, 'H': H, 'failed_ts': 0})
        return _MODEL
    except Exception as e:
        _MODEL['failed_ts'] = now
        logger.error(f"poisson_shadow: не удалось обучить модель: {e}")
        return None


def _probs(home_id, away_id, model, max_g=10):
    mu, a, b = model['params'][0], model['params'][1:1 + model['T']], model['params'][1 + model['T']:]
    i, j = model['idx'][home_id], model['idx'][away_id]
    H = model['H']
    lh = math.exp(mu + a[i] - b[j]) * math.sqrt(H)
    la = math.exp(mu + a[j] - b[i]) / math.sqrt(H)
    p = np.outer(poisson.pmf(range(max_g + 1), lh), poisson.pmf(range(max_g + 1), la))
    p1 = float(np.tril(p, -1).sum())
    px = float(np.trace(p))
    p2 = float(np.triu(p, 1).sum())
    return round(p1, 4), round(px, 4), round(p2, 4), round(lh, 3), round(la, 3)


def _load_logged():
    global _LOGGED
    if _LOGGED is not None:
        return _LOGGED
    _LOGGED = set()
    try:
        if os.path.exists(_SHADOW_FILE):
            with open(_SHADOW_FILE, encoding='utf-8') as fh:
                for line in fh:
                    try:
                        _LOGGED.add(str(json.loads(line)['fid']))
                    except Exception:
                        pass
    except Exception:
        pass
    return _LOGGED


def shadow_log_fixture(fid, home, away, league, match_time, home_id, away_id):
    """Записывает прогноз до матча. Вызывается из пайплайна матчей, новых API-запросов не делает."""
    try:
        if not fid or not home_id or not away_id:
            return False
        if str(fid) in _load_logged():
            return False
        model = _get_model()
        if model is None or home_id not in model['idx'] or away_id not in model['idx']:
            return False
        p1, px, p2, lh, la = _probs(home_id, away_id, model)
        rec = {
            'fid': str(fid), 'home': home, 'away': away, 'league': league,
            'match_time': match_time, 'home_id': home_id, 'away_id': away_id,
            'p1': p1, 'px': px, 'p2': p2, 'lh': lh, 'la': la,
            'logged_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'res': None,
        }
        with _LOCK:
            with open(_SHADOW_FILE, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
        _load_logged().add(str(fid))
        return True
    except Exception as e:
        logger.error(f"poisson_shadow log: {e}")
        return False


def shadow_settle(api, limit=5):
    """Дописывает результаты уже сыгранных матчей. Не больше limit запросов к API за вызов."""
    try:
        if not os.path.exists(_SHADOW_FILE):
            return 0
        with _LOCK:
            with open(_SHADOW_FILE, encoding='utf-8') as fh:
                recs = [json.loads(line) for line in fh if line.strip()]
        calls = 0
        changed = 0
        now = time.time()
        for rec in recs:
            if rec.get('res') or calls >= limit:
                continue
            kick = time.mktime(time.strptime(rec['match_time'], '%d.%m.%Y %H:%M')) if rec.get('match_time') else 0
            if now < kick + 3 * 3600:  # ждём, пока матч точно закончится
                continue
            calls += 1
            md = api.get_match_result(int(rec['fid']))
            if not md or not md.get('is_final'):
                continue
            hg, ag = md['goals']['home'], md['goals']['away']
            if hg is None or ag is None:
                continue
            rec['res'] = '1' if hg > ag else ('X' if hg == ag else '2')
            rec['score'] = f"{hg}-{ag}"
            changed += 1
        if changed:
            with _LOCK:
                with open(_SHADOW_FILE, 'w', encoding='utf-8') as fh:
                    for rec in recs:
                        fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
        return changed
    except Exception as e:
        logger.error(f"poisson_shadow settle: {e}")
        return 0
