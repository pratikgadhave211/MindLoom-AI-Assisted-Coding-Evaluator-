import pytest


def test_response_safety_uses_each_agent_policy(monkeypatch):
    from coding_agent.runtime.jev import check_response_safety
    seen = []
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"answers": {"response_risk": {"noul": 0.1}}}
    def post(url, headers, json, timeout):
        seen.append(json['questions']['response_risk']['instructions'])
        return Response()
    monkeypatch.setattr('coding_agent.runtime.jev.httpx.post', post)
    for role in ('code', 'collaboration', 'verification', 'compactor', 'report'):
        assert check_response_safety('output', 'fake-key', policy=role) == 0.1
    assert len(set(seen)) == 5


def test_jev_receives_prompt_and_returns_score(monkeypatch):
    from coding_agent.runtime.jev import check_input_safety

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"model": "jev-test", "answers": {"security_risk": {"noul": 0.96}}}

    def fake_post(url, headers, json, timeout):
        assert url == "https://api.typesafe.ai/v1/systemone"
        assert headers["Authorization"] == "Bearer fake-key"
        assert json["state"] == "Find the bug"
        assert json["questions"]["security_risk"]["type"] == "noul"
        return Response()

    monkeypatch.setattr("coding_agent.runtime.jev.httpx.post", fake_post)
    assert check_input_safety("Find the bug", "fake-key") == 0.96


@pytest.mark.parametrize("score", [None, -1, 2, "bad", True])
def test_jev_rejects_invalid_score(monkeypatch, score):
    from coding_agent.runtime.jev import check_input_safety

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"answers": {"security_risk": {"noul": score}}}

    monkeypatch.setattr("coding_agent.runtime.jev.httpx.post", lambda *args, **kwargs: Response())
    with pytest.raises(ValueError):
        check_input_safety("hello", "fake-key")
