"""OpenAI-compatible routing with key rotation, cooldown and fallback."""
import json
import logging
import time

import httpx

from .config import Settings
from .db import DB

log = logging.getLogger("hub.router")
QUOTA_WORDS = ("insufficient_quota", "quota exceeded", "exceeded your current quota", "per day", "daily limit")


class RouterError(Exception):
    def __init__(self, status: int, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.status, self.message, self.retry_after = status, message, retry_after


class Cooldowns:
    """Keyed by (provider, key index, model). key -1 = all keys, model '*' = all models."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.until, self.why, self.strikes = clock, {}, {}, {}

    def hit(self, key, base: float, reason: str, fixed: float | None = None):
        n = self.strikes.get(key, 0)
        self.strikes[key] = n + 1
        wait = fixed if fixed is not None else min(base * 2 ** n, 3600)
        self.until[key] = self.clock() + wait
        self.why[key] = reason

    def ok(self, key):
        self.strikes.pop(key, None)

    def remaining(self, provider, idx, model) -> float:
        keys = [(provider, i, m) for i in (idx, -1) for m in (model, "*")]
        return max(0.0, max(self.until.get(k, 0) - self.clock() for k in keys))

    def snapshot(self) -> list[dict]:
        now = self.clock()
        return [{"provider": p, "key": i + 1 if i >= 0 else "all", "model": m, "reason": self.why[(p, i, m)],
                 "seconds": int(t - now)} for (p, i, m), t in self.until.items() if t > now]


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return min(max(float(resp.headers["retry-after"]), 1), 86400)
    except (KeyError, ValueError):
        return None


class Router:
    def __init__(self, cfg: Settings, db: DB, client: httpx.AsyncClient | None = None):
        self.cfg, self.db = cfg, db
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(cfg.timeout, connect=10))
        self.cool = Cooldowns()
        self.turn: dict[str, int] = {}

    def targets(self, model: str) -> list[tuple[str, str]]:
        route = model.removeprefix("hub/")
        names = self.cfg.routes.get(route) or [model]
        out = []
        for name in names:
            provider, _, upstream = name.partition("/")
            if provider in self.cfg.providers and upstream:
                out.append((provider, upstream))
        if not out:
            raise RouterError(404, f"Unknown model or route: {model}")
        return out

    async def chat(self, body: dict) -> httpx.Response:
        """Return the first successful upstream response (unread if streaming).

        The response carries extensions['hub'] = (provider, model, started).
        """
        targets = self.targets(body["model"])
        last_error, waits, configured = None, [], False
        for name, model in targets:
            provider = self.cfg.providers[name]
            keys = provider.keys
            if not keys:
                continue
            configured = True
            start = self.turn.get(name, 0)
            self.turn[name] = (start + 1) % len(keys)
            for step in range(len(keys)):
                idx = (start + step) % len(keys)
                wait = self.cool.remaining(name, idx, model)
                if wait:
                    waits.append(wait)
                    continue
                payload = {**body, "model": model}
                if body.get("stream") and provider.stream_usage:
                    payload["stream_options"] = {**(body.get("stream_options") or {}), "include_usage": True}
                started = time.time()
                try:
                    request = self.client.build_request(
                        "POST", provider.base_url.rstrip("/") + "/chat/completions",
                        json=payload, headers={"Authorization": f"Bearer {keys[idx]}"} if keys[idx] else {})
                    resp = await self.client.send(request, stream=True)
                    if not (body.get("stream") and resp.status_code < 300):
                        await resp.aread()
                except httpx.HTTPError as e:
                    self.cool.hit((name, -1, model), 5, "network/timeout")
                    self.db.log_request(name, model, type(e).__name__, started)
                    last_error = RouterError(502, f"{name}: {type(e).__name__}")
                    break
                status = resp.status_code
                if status < 300:
                    self.cool.ok((name, idx, model))
                    self.cool.ok((name, -1, model))
                    resp.extensions["hub"] = (name, model, started)
                    return resp
                text = self.cfg.redact(resp.text[:500])
                self.db.log_request(name, model, status, started)
                log.warning("upstream error", extra={"data": {"provider": name, "model": model, "status": status}})
                last_error = RouterError(status, f"{name}: HTTP {status}: {text}")
                if status == 429 or status == 402:
                    quota = status == 402 or any(w in text.lower() for w in QUOTA_WORDS)
                    after = _retry_after(resp)
                    self.cool.hit((name, idx, model), 3600 if quota else 30,
                                  "quota exhausted" if quota else "rate limit", after)
                    waits.append(self.cool.remaining(name, idx, model))
                    continue
                if status in (401, 403):
                    self.cool.hit((name, idx, "*"), 3600, "key rejected")
                    continue
                if status >= 500 or status == 408:
                    self.cool.hit((name, -1, model), 10, f"HTTP {status}")
                break  # other 4xx: this provider cannot take the request, try the next one
        if not configured:
            raise RouterError(503, "No API key set for this route. Fill in .env and restart.")
        if waits:
            raise RouterError(429, "All providers/keys are cooling down or out of quota.", int(min(waits)) + 1)
        raise last_error or RouterError(502, "No provider could handle the request")

    async def relay(self, resp: httpx.Response):
        """Pass SSE bytes through unchanged (keeps tool calls intact) and record usage."""
        name, model, started = resp.extensions["hub"]
        usage, buffer, status = {}, b"", resp.status_code
        try:
            async for chunk in resp.aiter_bytes():
                yield chunk
                buffer += chunk
                *lines, buffer = buffer.split(b"\n")
                for line in lines:
                    if line.startswith(b"data:") and b'"usage"' in line:
                        try:
                            usage = json.loads(line[5:]).get("usage") or usage
                        except (ValueError, AttributeError):
                            pass
        except httpx.HTTPError as e:
            # Part of the answer is already with the client, so no transparent retry.
            status = type(e).__name__
            self.cool.hit((name, -1, model), 10, "stream broken")
            yield b'data: {"error":{"message":"upstream stream interrupted","type":"hub_error"}}\n\n'
        finally:
            await resp.aclose()
            self.db.log_request(name, model, status, started, usage)
