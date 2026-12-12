"""Offline tests for the LLM client (mock HTTP transport, temp cache)."""
import json

import httpx
import pytest
from pydantic import BaseModel

from bookgraph import llm


class Answer(BaseModel):
    name: str
    count: int


def ok(content, cost=0.001):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": cost},
    })


@pytest.fixture
def client_factory(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)

    def make(handler):
        cache = llm.ResponseCache(tmp_path / "c.sqlite")
        return llm.LLMClient("smoke", cache=cache, transport=httpx.MockTransport(handler))
    return make


def test_structured_output_and_cache(client_factory):
    calls = []

    def handler(req):
        body = json.loads(req.content)
        calls.append(body)
        assert body["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
        return ok('```json\n{"name": "Darcy", "count": 3}\n```')

    c = client_factory(handler)
    msgs = [{"role": "user", "content": "hi"}]
    r1 = c.complete(msgs, schema=Answer)
    r2 = c.complete(msgs, schema=Answer)
    assert r1.parsed == Answer(name="Darcy", count=3) and not r1.cached
    assert r2.cached and r2.parsed == r1.parsed
    assert len(calls) == 1


def test_fallback_on_missing_model(client_factory):
    def handler(req):
        body = json.loads(req.content)
        if body["model"] == "openrouter/free":
            return httpx.Response(404, json={"error": {"message": "No endpoints found for model"}})
        return ok('{"name": "Emma", "count": 1}')

    r = client_factory(handler).complete([{"role": "user", "content": "x"}], schema=Answer)
    assert r.model == "openrouter:deepseek/deepseek-v4.1-flash@baidu/fp8"


def test_repair_retry(client_factory):
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        return ok('{"name": "Jo"}') if n["i"] == 1 else ok('{"name": "Jo", "count": 2}')

    r = client_factory(handler).complete([{"role": "user", "content": "x"}], schema=Answer)
    assert r.parsed.count == 2 and n["i"] == 2
    assert r.usage["cost"] == pytest.approx(0.002)


def test_429_retry_then_success(client_factory):
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        if n["i"] < 3:
            return httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}})
        return ok("plain text")

    r = client_factory(handler).complete([{"role": "user", "content": "x"}])
    assert r.parsed == "plain text" and n["i"] == 3


def test_missing_key(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    c = llm.LLMClient("smoke", cache=llm.ResponseCache(tmp_path / "c.sqlite"))
    with pytest.raises(llm.LLMError, match="OPENROUTER_API_KEY"):
        c.complete([{"role": "user", "content": "x"}])


def test_provider_pin(client_factory):
    seen = {}

    def handler(req):
        body = json.loads(req.content)
        seen.update(body)
        r = ok('{"name": "Wendy", "count": 1}')
        return httpx.Response(200, json={**r.json(), "provider": "Baidu"})

    c = client_factory(handler)
    c.models = ["openrouter:deepseek/deepseek-v4.1-flash@baidu/fp8"]
    r = c.complete([{"role": "user", "content": "x"}], schema=Answer)
    assert seen["model"] == "deepseek/deepseek-v4.1-flash"
    assert seen["provider"] == {"order": ["baidu/fp8"], "allow_fallbacks": False, "require_parameters": True}
    assert r.usage["provider"] == "Baidu"
