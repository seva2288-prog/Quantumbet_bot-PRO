# -*- coding: utf-8 -*-
"""/api/admin/apifootball: только разрешённые эндпоинты, без сети."""
import pytest

pytest.importorskip('flask')


@pytest.fixture
def client(monkeypatch):
    from botcore import common, routes_data
    monkeypatch.setattr(common, 'ADMIN_TOKEN', 'tok')
    calls = []

    def fake(endpoint, params=None):
        calls.append((endpoint, params))
        return {'response': [{'ok': 1}]}

    monkeypatch.setattr(routes_data.football_api, '_make_request', fake)
    c = routes_data.app.test_client()
    c.calls = calls
    return c


def test_requires_token(client):
    assert client.get('/api/admin/apifootball?endpoint=/fixtures').status_code == 401


def test_rejects_other_endpoints(client):
    r = client.get('/api/admin/apifootball?endpoint=/predictions', headers={'X-Admin-Token': 'tok'})
    assert r.status_code == 400
    assert client.calls == []


def test_forwards_params(client):
    r = client.get('/api/admin/apifootball?endpoint=/fixtures&league=39&season=2024',
                   headers={'X-Admin-Token': 'tok'})
    assert r.status_code == 200
    assert r.get_json() == {'response': [{'ok': 1}]}
    assert client.calls == [('/fixtures', {'league': '39', 'season': '2024'})]


def test_allows_odds(client):
    r = client.get('/api/admin/apifootball?endpoint=/odds&fixture=1', headers={'X-Admin-Token': 'tok'})
    assert r.status_code == 200
    assert client.calls == [('/odds', {'fixture': '1'})]
