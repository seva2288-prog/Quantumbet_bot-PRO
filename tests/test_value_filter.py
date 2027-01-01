# -*- coding: utf-8 -*-
"""Пометка ставок на победу «сильная» / «слабая»: данные, правило, счёт. Без сети."""
import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from app.config import Config
from botcore import clv_tracker, value_filter as vf

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
HEAD = 'Date,HomeTeam,AwayTeam,FTR,FTHG,FTAG,HS,AS,HC,AC,PSH,PSD,PSA,PSCH,PSCD,PSCA,Avg>2.5,Avg<2.5,AvgC>2.5,AvgC<2.5'


def season(rounds=8, hc=9):
    """К «Арсеналу» линия шла и бил он много, у «Челси» наоборот. Кэф на ТБ у всех падал, голов меньше, чем по ударам."""
    out = [HEAD]
    for i in range(rounds):
        d = (date(2026, 10, 1) + timedelta(days=7 * i)).strftime('%d/%m/%Y')
        out.append(f'{d},Arsenal,Leeds,H,1,0,22,5,{hc},2,2.10,3.50,3.60,1.90,3.60,4.20,2.00,1.85,1.85,2.00')
        out.append(f'{d},Chelsea,Everton,A,0,1,5,20,2,9,1.90,3.60,4.20,2.10,3.50,3.60,2.00,1.85,1.85,2.00')
    return '\n'.join(out)


def fetch(url):
    if url.endswith('2627/E0.csv'):
        return season()
    raise OSError('нет файла')


@pytest.fixture(autouse=True)
def tmp(tmp_path):
    clv_tracker.set_db_path(str(tmp_path / 'clv.db'))
    vf.set_path(str(tmp_path / 'vf.json'))
    yield
    clv_tracker._db_path = None
    vf.set_path(None)


def match(fid=1, home='Arsenal', away='Chelsea', bet='П1', league='Premier League', src='value'):
    return {'fixture_id': fid, 'home': home, 'away': away, 'league': league, 'source': src,
            'match_time': '20.12.2026 18:00', 'best_bet': {'type': bet, 'label': bet, 'odds': 2.0, 'bookmaker': 'Bet365'}}


def strength(fid=1):
    return next(iter(clv_tracker.clv_by_fixture([fid])[fid]['strength'].values()), None)


def test_supremacy_sign_and_size():
    assert abs(vf.supremacy(.37, .37, .5)) < .01
    assert 1.0 < vf.supremacy(.65, .15, .55) < 1.6


def test_strong_weak_and_mixed():
    assert vf.refresh(NOW, fetch) == 1
    tag = lambda h, a, s, **k: (vf.assess(h, a, s, '2026-12-20', **k) or {}).get('tag')
    assert tag('Arsenal', 'Chelsea', 'П1') == 'strong'
    assert tag('Arsenal', 'Chelsea', 'П2') == 'weak'
    assert tag('Chelsea', 'Arsenal', 'П2') == 'strong'
    assert tag('Arsenal', 'Chelsea', 'X') is None
    assert tag('Arsenal', 'Chelsea', 'П1', league='FA Cup') is None
    assert tag('Arsenal', 'Нет такой', 'П1') is None


def test_corners_against_make_win_ordinary():
    vf.refresh(NOW, lambda u: season(hc=0).replace(',2,9,', ',9,0,') if u.endswith('2627/E0.csv') else fetch(u))
    a = vf.assess('Arsenal', 'Chelsea', 'П1', '2026-12-20')
    assert a['tag'] == 'mixed' and a['line'] > 0 and a['shots'] > 0 and a['corners'] < 0


def test_marks_of_old_rule_are_recounted():
    vf.refresh(NOW, fetch)
    clv_tracker.record_pick(match(), now=NOW)
    with clv_tracker._conn() as c:
        c.execute("UPDATE clv_picks SET strength='weak', strength_rule=NULL")
    assert vf.tag_picks() == 1 and strength() == 'strong'
    assert vf.tag_picks() == 0


def test_only_past_matches_and_not_stale():
    vf.refresh(NOW, fetch)
    assert vf.assess('Arsenal', 'Chelsea', 'П1', '2026-10-20') is None         # сыграно меньше пяти
    assert vf.assess('Arsenal', 'Chelsea', 'П1', '2027-05-01') is None         # база устарела


def test_failed_download_keeps_old_rows():
    vf.refresh(NOW, fetch)
    assert vf.refresh(NOW, lambda u: (_ for _ in ()).throw(OSError())) == 0
    assert vf.assess('Arsenal', 'Chelsea', 'П1', '2026-12-20')


def test_pick_is_tagged_and_counted_separately():
    vf.refresh(NOW, fetch)
    assert clv_tracker.record_pick(match(), now=NOW)
    assert clv_tracker.record_pick(match(2, bet='П2'), now=NOW)
    assert clv_tracker.record_pick(match(3, src='line_movement'), now=NOW)     # не «кэф выше честного»
    assert clv_tracker.record_pick(match(1, src='paper_late_value'), now=NOW)  # та же ставка на бумаге
    assert (strength(1), strength(2), strength(3)) == ('strong', 'weak', None)
    later = NOW + timedelta(days=1)
    assert [(s['market'], s['group'], s['tag'], s['n']) for s in vf.summary(later)] == [
        ('win', 'real', 'strong', 1), ('win', 'real', 'weak', 1)]
    assert 'Сильные и слабые' in clv_tracker.build_report(days=7, now=later)
    assert 'Слабая' in vf.signal_line(match(bet='П2'), NOW)
    assert vf.signal_line(match(src='line_movement'), NOW) == ''


def test_totals_are_tagged_by_their_own_rule():
    vf.refresh(NOW, fetch)
    assert clv_tracker.record_pick(match(bet='ТБ 2.5'), now=NOW)
    assert clv_tracker.record_pick(match(2, bet='ТМ 2.5', src='tm25_standard'), now=NOW)
    assert clv_tracker.record_pick(match(3, bet='ТБ 2.5', src='paper_fav_over'), now=NOW)
    assert clv_tracker.clv_by_fixture([1])[1]['strength'] == {'ТБ 2.5': 'strong'} and strength(2) == 'weak'
    assert [(s['name'], s['n']) for s in vf.summary(NOW + timedelta(days=1))] == [('Тотал: сильные', 1), ('Тотал: слабые', 1)]


def test_file_of_old_format_is_downloaded_again(tmp_path):
    (tmp_path / 'vf.json').write_text('{"at": "2026-12-19", "rows": {"2627_E0": [["2026-12-01", "A", "B", 0.1, 1.0]]}}')
    assert vf.states() == {} and not vf._load()
    assert vf.refresh(NOW, fetch) == 1


def test_picks_before_first_download_are_tagged_later():
    assert clv_tracker.record_pick(match(), now=NOW) and strength() is None
    vf.refresh(NOW, fetch)
    assert vf.tag_picks() == 1 and strength() == 'strong'


def test_flag_off(monkeypatch):
    monkeypatch.setattr(Config, 'VALUE_FILTER_ENABLED', False)
    vf.refresh(NOW, fetch)
    assert clv_tracker.record_pick(match(), now=NOW) and strength() is None


def test_old_database_gets_columns(tmp_path):
    p = str(tmp_path / 'old.db')
    clv_tracker.set_db_path(p)
    with sqlite3.connect(p) as c:
        for col in ('strength', 'strength_line', 'strength_shots', 'strength_corners', 'strength_rule'):
            c.execute(f'ALTER TABLE clv_picks DROP COLUMN {col}')
    clv_tracker.set_db_path(p)
    assert clv_tracker.record_pick(match(), now=NOW) and strength() is None
