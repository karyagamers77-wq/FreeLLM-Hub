import asyncio
import sys
from pathlib import Path

import psutil
import pytest

from hub import agents
from hub.db import DB
from hub.guard import Guard
from hub.tasks import Tasks


def script_agent(monkeypatch, code):
    """Stand in for an agent CLI with a real Python child process."""
    monkeypatch.setattr(agents, "prepare", lambda cfg, *a: agents.Run([[sys.executable, "-c", code]], {**_env()}))


def _env():
    import os
    return dict(os.environ)


@pytest.fixture
def tasks(cfg):
    return Tasks(cfg, DB(cfg.data / "t.db"), Guard(cfg), tick=0.05)


def add(tasks, **kw):
    tid = tasks.add("aider", "p", kw.pop("workspace", "w"), "code", **kw)
    tasks.approve(tid)
    return tid


def state(tasks, tid):
    return tasks.db.one("SELECT * FROM tasks WHERE id=?", tid)


async def drain(tasks):
    tasks.step()
    await asyncio.gather(*tasks.running.values(), return_exceptions=True)


def test_needs_approval_and_workspace_is_confined(tasks):
    async def go():
        tid = tasks.add("aider", "p", "w", "code")
        await drain(tasks)
        assert state(tasks, tid)["status"] == "awaiting_approval"
    asyncio.run(go())
    with pytest.raises(ValueError):
        tasks.add("aider", "p", "../outside", "code")


def test_priority_and_single_agent(tasks, monkeypatch):
    script_agent(monkeypatch, "print('ran')")

    async def go():
        low, high = add(tasks), add(tasks, priority=5)
        tasks.step(), tasks.step()
        assert list(tasks.running) == [high]
        await asyncio.gather(*tasks.running.values())
        assert state(tasks, high)["status"] == "done" and state(tasks, low)["status"] == "queued"
        assert "ran" in tasks.log_path(high).read_text()
    asyncio.run(go())


def test_retry_then_fail(tasks, monkeypatch):
    script_agent(monkeypatch, "raise SystemExit(3)")

    async def go():
        tid = add(tasks, max_attempts=2)
        await drain(tasks)
        assert state(tasks, tid)["status"] == "queued"
        tasks.db.update_task(tid, not_before=0)
        await drain(tasks)
        assert state(tasks, tid)["status"] == "failed" and "exit code 3" in state(tasks, tid)["note"]
    asyncio.run(go())


def test_cancel_kills_whole_tree_but_nothing_else(tasks, monkeypatch, tmp_path):
    pidfile = tmp_path / "pid"
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    script_agent(monkeypatch, "import subprocess,time,pathlib;"
                 f"p=subprocess.Popen({sleeper!r});pathlib.Path({str(pidfile)!r}).write_text(str(p.pid));time.sleep(60)")

    async def go():
        bystander = await asyncio.create_subprocess_exec(*sleeper)
        tid = add(tasks)
        tasks.step()
        while not (pidfile.exists() and pidfile.read_text()):
            await asyncio.sleep(0.05)
        grandchild = int(pidfile.read_text())
        assert await tasks.cancel(tid)
        await asyncio.sleep(0.2)
        assert not psutil.pid_exists(grandchild) or psutil.Process(grandchild).status() == "zombie"
        assert bystander.returncode is None and state(tasks, tid)["status"] == "cancelled"
        bystander.kill()
        await bystander.wait()
    asyncio.run(go())


def test_guard_defers_start_and_stops_on_critical_ram(tasks, monkeypatch, cfg):
    script_agent(monkeypatch, "import time; time.sleep(60)")

    async def go():
        tid = add(tasks)
        cfg.min_free_mb = 10**9
        await drain(tasks)
        assert state(tasks, tid)["status"] == "queued" and "free RAM" in tasks.blocked
        cfg.min_free_mb, cfg.critical_free_mb = 0, 10**9
        await drain(tasks)
        row = state(tasks, tid)
        assert row["status"] == "queued" and row["attempts"] == 0 and "low RAM" in row["note"]
    asyncio.run(go())


def test_recovery_after_restart_asks_again(tasks, cfg):
    tid = add(tasks)
    tasks.db.update_task(tid, status="running")
    fresh = Tasks(cfg, DB(cfg.data / "t.db"), Guard(cfg))
    fresh.recover()
    assert state(fresh, tid)["status"] == "awaiting_approval"


def test_shutdown_keeps_task_for_later(tasks, monkeypatch):
    script_agent(monkeypatch, "import time; time.sleep(60)")

    async def go():
        tid = add(tasks)
        tasks.step()
        await asyncio.sleep(0.3)
        await tasks.shutdown()
        assert state(tasks, tid)["status"] == "awaiting_approval"
    asyncio.run(go())


def test_agent_env_has_no_provider_keys(cfg, monkeypatch):
    monkeypatch.setattr(agents, "resolve", lambda name: [name])
    monkeypatch.setattr(agents.opencode.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": "2.7.0"}))
    for name, agent in agents.AGENTS.items():
        if agents.WINDOWS and not agent.windows:
            continue
        run = agents.prepare(cfg, name, "hello & del *", "w", "code")
        assert "A_KEY" not in run.env and "a-key-1111" not in str(run.commands)


def test_windows_npm_shim_is_unwrapped(tmp_path, monkeypatch):
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / "node_modules" / "x" / "cli").write_text("")
    shim = tmp_path / "x.cmd"
    shim.write_text('IF EXIST "%dp0%\\node.exe" (\n SET "_prog=%dp0%\\node.exe"\n)\n'
                    '"%_prog%" "%dp0%\\node_modules\\x\\cli" %*\n')
    monkeypatch.setenv("HUB_BIN_X", str(shim))
    monkeypatch.setattr(agents.shutil, "which", lambda n: "/bin/node" if n == "node" else None)
    node, script = agents.resolve("x")
    assert node == "/bin/node" and Path(script) == tmp_path / "node_modules" / "x" / "cli"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_job_object_caps_memory_and_lowers_priority(tasks, monkeypatch, cfg):
    cfg.agent_mem_mb = 300
    script_agent(monkeypatch, "import psutil; print(psutil.Process().nice() == psutil.BELOW_NORMAL_PRIORITY_CLASS)\n"
                              "try: bytearray(600 << 20)\nexcept MemoryError: print('capped')")

    async def go():
        tid = add(tasks)
        await drain(tasks)
        assert tasks.log_path(tid).read_text().split() == ["True", "capped"]
    asyncio.run(go())


def test_guard_survives_hidden_cpu_stats(cfg, monkeypatch):
    def denied(*a):
        raise PermissionError
    monkeypatch.setattr(psutil, "cpu_percent", denied)
    assert Guard(cfg).sample()["cpu"] == 0.0
