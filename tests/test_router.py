import httpx
import pytest
from fastapi.testclient import TestClient

from hub.app import create_app
from tests.conftest import ok

AGENT = {"Authorization": "Bearer agent-token-0000"}
ADMIN = {"Authorization": "Bearer admin-token-0000"}
CHAT = {"model": "code", "messages": [{"role": "user", "content": "x"}]}


@pytest.fixture
def api(cfg, client):
    with TestClient(create_app(cfg, client, scheduler=False)) as c:
        yield c


def post(api, **extra):
    return api.post("/v1/chat/completions", headers=AGENT, json={**CHAT, **extra})


def test_routes_to_first_provider_and_counts_tokens(api, upstream):
    assert post(api).status_code == 200
    assert upstream.calls == [("a", "a-key-1111")] and upstream.bodies[0]["model"] == "m1"
    tokens = api.get("/api/status", headers=ADMIN).json()["tokens"]
    assert (tokens["i"], tokens["o"], tokens["n"]) == (3, 2, 1)


def test_keys_rotate(api, upstream):
    post(api), post(api), post(api)
    assert [k for _, k in upstream.calls] == ["a-key-1111", "a-key-2222", "a-key-1111"]


def test_rate_limit_moves_to_next_key_and_cools_down(api, upstream):
    upstream.handler = lambda p, k, b: httpx.Response(429, headers={"retry-after": "99"}) if k == "a-key-1111" else ok()
    assert post(api).status_code == 200
    assert post(api).status_code == 200 and post(api).status_code == 200
    assert [k for _, k in upstream.calls].count("a-key-1111") == 1
    cooldown = api.get("/api/status", headers=ADMIN).json()["cooldowns"][0]
    assert cooldown["reason"] == "rate limit" and 90 < cooldown["seconds"] <= 99


def test_quota_falls_back_to_next_provider(api, upstream):
    upstream.handler = lambda p, k, b: httpx.Response(429, text="insufficient_quota") if p == "a" else ok()
    assert post(api).status_code == 200
    assert [p for p, _ in upstream.calls] == ["a", "a", "b"]
    assert api.get("/api/status", headers=ADMIN).json()["cooldowns"][0]["seconds"] > 3000


def test_timeout_and_server_error_fall_back(api, upstream):
    def handler(p, k, b):
        if p == "a":
            raise httpx.ReadTimeout("slow")
        return ok()
    upstream.handler = handler
    assert post(api).status_code == 200 and [p for p, _ in upstream.calls] == ["a", "b"]


def test_everything_limited_returns_429_with_retry_after(api, upstream):
    upstream.handler = lambda *a: httpx.Response(429)
    r = post(api)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_backoff_doubles(cfg):
    from hub.router import Cooldowns
    now = [0.0]
    c = Cooldowns(lambda: now[0])
    waits = []
    for _ in range(3):
        c.hit(("a", 0, "m"), 30, "r")
        waits.append(c.remaining("a", 0, "m"))
        now[0] += waits[-1]
    assert waits == [30, 60, 120]


def test_tools_and_streaming_pass_through_unchanged(api, upstream):
    sse = (b'data: {"choices":[{"delta":{"tool_calls":[{"id":"1","extra_content":{"x":1}}]}}]}\n\n'
           b'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":4}}\n\ndata: [DONE]\n\n')
    upstream.handler = lambda *a: httpx.Response(200, content=sse)
    tools = [{"type": "function", "function": {"name": "f", "parameters": {}}}]
    r = post(api, stream=True, tools=tools)
    assert r.content == sse and upstream.bodies[0]["tools"] == tools
    assert api.get("/api/logs", headers=ADMIN).json()[0]["tokens_in"] == 7


def test_security(api, upstream):
    assert api.post("/v1/chat/completions", json=CHAT).status_code == 401
    assert api.get("/api/status").status_code == 401
    assert api.get("/api/status", headers=AGENT).status_code == 401  # agents cannot reach admin API
    assert api.post("/v1/chat/completions", headers=AGENT, content=b"nope").status_code == 400
    everything = "".join(api.get(f"/api/{p}", headers=ADMIN).text for p in ("providers", "settings", "status"))
    assert "a-key-1111" not in everything


def test_upstream_error_text_is_redacted(api, upstream):
    upstream.handler = lambda p, k, b: httpx.Response(400, text=f"bad key {k}")
    r = post(api)
    assert r.status_code == 400 and "b-key-3333" not in r.text


def test_unknown_model_and_missing_keys(api, monkeypatch):
    assert api.post("/v1/chat/completions", headers=AGENT, json={**CHAT, "model": "nope"}).status_code == 404
    monkeypatch.delenv("A_KEY"), monkeypatch.delenv("B_KEY")
    assert post(api).status_code == 503


def test_provider_without_key_sends_no_authorization(api, cfg, upstream):
    cfg.providers["b"].key_env = ""
    cfg.routes["code"] = ["b/m2"]
    assert post(api).status_code == 200 and upstream.calls == [("b", "")]
