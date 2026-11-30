from fastapi.testclient import TestClient


def test_challenge_catalog_requires_token_and_exposes_only_candidate_details(monkeypatch):
    from coding_agent.api import create_app
    from coding_agent import api
    from types import SimpleNamespace

    monkeypatch.setattr(api, 'load_config', lambda: SimpleNamespace(checkpoint_database_url='test'))
    monkeypatch.setattr(api, 'list_challenges', lambda url: [{'id': 'flaskr-secure-search', 'title': 'Secure, searchable blog posts', 'summary': 'Fix the project.'}])
    client = TestClient(create_app(manager=object(), token='test'))
    assert client.get('/challenges').status_code == 401
    response = client.get('/challenges', headers={'Authorization': 'Bearer test'})
    assert response.status_code == 200
    challenges = response.json()['challenges']
    assert len(challenges) == 1
    assert challenges[0]['id'] == 'flaskr-secure-search'
    assert challenges[0]['title']
    assert 'reference' not in repr(challenges).lower()
