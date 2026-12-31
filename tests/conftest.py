import json

import httpx
import pytest

from hub.config import Provider, Settings


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("A_KEY", "a-key-1111,a-key-2222")
    monkeypatch.setenv("B_KEY", "b-key-3333")
    s = Settings(data=tmp_path / "data", workspaces=tmp_path / "ws",
                 providers={"a": Provider("a", "http://a.test/v1", ["m1"], "A_KEY"),
                            "b": Provider("b", "http://b.test/v1", ["m2"], "B_KEY")},
                 routes={"code": ["a/m1", "b/m2"]}, min_free_mb=0, max_cpu=100, critical_free_mb=0,
                 agent_mem_mb=0, admin_token="admin-token-0000", agent_token="agent-token-0000")
    s.data.mkdir()
    s.workspaces.mkdir()
    return s


def ok(content="hi"):
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}],
                                     "usage": {"prompt_tokens": 3, "completion_tokens": 2}})


class Upstream:
    """Mock providers: `handler(provider, key, body)` returns an httpx.Response."""

    def __init__(self):
        self.calls, self.bodies = [], []
        self.handler = lambda provider, key, body: ok()

    def __call__(self, request: httpx.Request):
        provider, key = request.url.host.split(".")[0], request.headers.get("authorization", "Bearer ").removeprefix("Bearer ")
        body = json.loads(request.content)
        self.calls.append((provider, key))
        self.bodies.append(body)
        return self.handler(provider, key, body)


@pytest.fixture
def upstream():
    return Upstream()


@pytest.fixture
def client(upstream):
    return httpx.AsyncClient(transport=httpx.MockTransport(upstream))
