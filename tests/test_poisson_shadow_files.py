# -*- coding: utf-8 -*-
"""poisson_shadow: работа без ht_matches.json и без спама ошибками. Без сети."""
import json
import logging
import random

import pytest

from botcore import poisson_shadow as ps


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(ps, '_MODEL', {'ts': 0.0, 'params': None, 'idx': None, 'T': 0, 'H': 1.0})
    return tmp_path


def test_trains_without_ht_matches(data_dir):
    rnd = random.Random(1)
    rows = [[39, 0, rnd.randint(1, 20), rnd.randint(21, 40), rnd.randint(0, 3), rnd.randint(0, 3)]
            for _ in range(400)]
    (data_dir / 'ht_team_matches.json').write_text(json.dumps({'rows': rows}))
    m = ps._get_model()
    assert m is not None and m['H'] == ps._DEFAULT_H and m['T'] == 40


def test_missing_team_file_logs_once(data_dir, caplog):
    caplog.set_level(logging.ERROR, logger=ps.logger.name)
    for _ in range(5):
        assert ps._get_model() is None
    assert len([r for r in caplog.records if 'poisson_shadow' in r.getMessage()]) == 1
