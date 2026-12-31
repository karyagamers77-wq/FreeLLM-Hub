import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agents
from .config import ROOT, Settings
from .db import DB
from .guard import Guard
from .router import Router, RouterError
from .tasks import Tasks

MAX_BODY = 10 * 1024 * 1024


class NewTask(BaseModel):
    agent: str
    prompt: str = Field(min_length=1, max_length=16000)
    workspace: str = Field(default="default", max_length=200)
    route: str = "code"
    priority: int = Field(default=0, ge=-10, le=10)
    max_attempts: int = Field(default=1, ge=1, le=5)
    timeout: int = Field(default=1800, ge=10, le=14400)


class Limits(BaseModel):
    max_cpu: float = Field(ge=10, le=100)
    min_free_mb: int = Field(ge=256, le=65536)
    critical_free_mb: int = Field(ge=128, le=65536)
    agent_mem_mb: int = Field(ge=0, le=65536)
    agent_cpu_percent: int = Field(ge=5, le=100)


def create_app(cfg: Settings, client=None, scheduler: bool = True) -> FastAPI:
    db = DB(cfg.data / "hub.db")
    router = Router(cfg, db, client)
    guard = Guard(cfg)
    tasks = Tasks(cfg, db, guard)

    @asynccontextmanager
    async def lifespan(app):
        if scheduler:
            tasks.start()
        yield
        await tasks.shutdown()
        await router.client.aclose()

    app = FastAPI(title="FreeLLM-Hub", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.cfg, app.state.db, app.state.router, app.state.tasks = cfg, db, router, tasks
    app.state.server = None

    def bearer(*allowed):
        def check(authorization: str = Header(default="")):
            given = authorization.removeprefix("Bearer ").encode()
            if not any(secrets.compare_digest(given, getattr(cfg, a).encode()) for a in allowed):
                raise HTTPException(401, "invalid or missing token")
        return Depends(check)

    llm = [bearer("admin_token", "agent_token")]
    admin = [bearer("admin_token")]  # agents must not be able to create or approve tasks

    @app.exception_handler(RouterError)
    async def router_error(_, e: RouterError):
        headers = {"Retry-After": str(e.retry_after)} if e.retry_after else None
        return JSONResponse({"error": {"message": e.message, "type": "hub_error"}}, e.status, headers)

    @app.post("/v1/chat/completions", dependencies=llm)
    async def chat(request: Request):
        raw = bytearray()
        async for part in request.stream():
            raw += part
            if len(raw) > MAX_BODY:
                raise HTTPException(413, "request too large")
        try:
            import json
            body = json.loads(raw)
            assert isinstance(body["model"], str) and isinstance(body["messages"], list) and body["messages"]
        except (ValueError, KeyError, TypeError, AssertionError):
            raise HTTPException(400, "need a JSON body with 'model' and a non-empty 'messages' list")
        resp = await router.chat(body)
        if body.get("stream"):
            return StreamingResponse(router.relay(resp), media_type="text/event-stream")
        name, model, started = resp.extensions["hub"]
        try:
            usage = resp.json().get("usage")
        except (ValueError, AttributeError):
            usage = None
        db.log_request(name, model, resp.status_code, started, usage)
        return Response(resp.content, resp.status_code, media_type="application/json")

    @app.get("/v1/models", dependencies=llm)
    def models():
        ids = [*cfg.routes, *(f"{p.name}/{m}" for p in cfg.providers.values() for m in p.models)]
        return {"object": "list", "data": [{"id": i, "object": "model", "owned_by": "hub"} for i in ids]}

    @app.get("/api/status", dependencies=admin)
    def status():
        sample = guard.sample()
        tokens = db.one("SELECT COALESCE(SUM(tokens_in),0) i, COALESCE(SUM(tokens_out),0) o, COUNT(*) n, "
                        "COALESCE(SUM(status NOT LIKE '2%'),0) errors, COALESCE(SUM(status='429'),0) limited "
                        "FROM requests")
        return {
            "resources": sample,
            "guard": {"blocked": guard.blocked_reason(sample), "waiting": tasks.blocked,
                      "critical": guard.critical(sample)},
            "tokens": tokens,
            "running": db.all("SELECT id,agent,route FROM tasks WHERE status='running'"),
            "queued": db.one("SELECT COUNT(*) n FROM tasks WHERE status='queued'")["n"],
            "last_request": db.one("SELECT provider,model,status FROM requests ORDER BY id DESC LIMIT 1"),
            "cooldowns": router.cool.snapshot(),
        }

    @app.get("/api/providers", dependencies=admin)
    def providers():
        cooling = router.cool.snapshot()
        return [{"name": p.name, "base_url": p.base_url, "key_env": p.key_env, "keys": len(p.keys) if p.key_env else None,
                 "models": p.models, "cooldowns": [c for c in cooling if c["provider"] == p.name]}
                for p in cfg.providers.values()]

    @app.get("/api/models", dependencies=admin)
    def routes():
        return [{"route": k, "order": v} for k, v in cfg.routes.items()]

    @app.get("/api/agents", dependencies=admin)
    def agent_status():
        return agents.status()

    @app.get("/api/tasks", dependencies=admin)
    def task_list():
        return db.all("SELECT * FROM tasks ORDER BY id DESC LIMIT 200")

    @app.post("/api/tasks", dependencies=admin, status_code=201)
    def task_add(task: NewTask):
        try:
            return {"id": tasks.add(**task.model_dump())}
        except (ValueError, OSError) as e:
            raise HTTPException(422, str(e))

    @app.post("/api/tasks/{task_id}/approve", dependencies=admin)
    async def task_approve(task_id: int):
        if not tasks.approve(task_id):
            raise HTTPException(409, "task is not awaiting approval")
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/cancel", dependencies=admin)
    async def task_cancel(task_id: int):
        if not await tasks.cancel(task_id):
            raise HTTPException(409, "task cannot be cancelled")
        return {"ok": True}

    @app.get("/api/tasks/{task_id}/log", dependencies=admin)
    def task_log(task_id: int):
        path = tasks.log_path(task_id)
        if not path.exists():
            return {"log": ""}
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size - 50_000))
            return {"log": cfg.redact(f.read().decode("utf-8", "replace"))}

    @app.get("/api/logs", dependencies=admin)
    def logs():
        return db.all("SELECT * FROM requests ORDER BY id DESC LIMIT 200")

    @app.get("/api/settings", dependencies=admin)
    def settings():
        return {**{k: getattr(cfg, k) for k in Limits.model_fields}, "host": cfg.host, "port": cfg.port,
                "max_agents": cfg.max_agents, "workspaces": str(cfg.workspaces)}

    @app.put("/api/settings", dependencies=admin)
    def save_settings(limits: Limits):
        for key, value in limits.model_dump().items():
            setattr(cfg, key, value)
            db.run("INSERT OR REPLACE INTO settings VALUES(?,?)", key, value)
        return {"ok": True}

    @app.post("/api/shutdown", dependencies=admin)
    async def shutdown():
        if app.state.server is None:
            raise HTTPException(409, "not running under the hub launcher")
        app.state.server.should_exit = True
        return {"ok": True}

    dist = ROOT / "dashboard" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
    else:
        logging.getLogger("hub").warning("dashboard not built: run install.bat")
    return app
