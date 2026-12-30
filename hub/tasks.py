"""Persistent task queue. Agents are spawned only while a task runs."""
import asyncio
import logging
import time
from pathlib import Path

from . import agents
from .config import Settings
from .db import DB
from .guard import Guard, Owned

log = logging.getLogger("hub.tasks")
ACTIVE = ("awaiting_approval", "queued", "running")


class Tasks:
    def __init__(self, cfg: Settings, db: DB, guard: Guard, tick: float = 2):
        self.cfg, self.db, self.guard, self.tick = cfg, db, guard, tick
        self.running: dict[int, asyncio.Task] = {}
        self.loop_task = None
        self.blocked = ""
        self.stopping = False
        for key, value in ((r["key"], r["value"]) for r in db.all("SELECT * FROM settings")):
            setattr(cfg, key, type(getattr(cfg, key))(value))

    def recover(self):
        """After a crash, never re-run a half-finished agent without asking again."""
        self.db.run("UPDATE tasks SET status='awaiting_approval', note='interrupted by restart; approve to re-run' "
                    "WHERE status='running'")

    def check_workspace(self, workspace: str) -> str:
        path = (self.cfg.workspaces / workspace).resolve()
        if not path.is_relative_to(self.cfg.workspaces):
            raise ValueError(f"workspace must be inside {self.cfg.workspaces}")
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    def add(self, agent: str, prompt: str, workspace: str, route: str, priority: int = 0,
            max_attempts: int = 1, timeout: int = 1800) -> int:
        if agent not in agents.AGENTS:
            raise ValueError("unknown agent")
        if route not in self.cfg.routes:
            raise ValueError("unknown route")
        return self.db.run(
            "INSERT INTO tasks(agent,prompt,workspace,route,priority,status,max_attempts,timeout,created) "
            "VALUES(?,?,?,?,?,'awaiting_approval',?,?,?)",
            agent, prompt, self.check_workspace(workspace), route, priority, max_attempts, timeout, time.time())

    def approve(self, task_id: int) -> bool:
        task = self.db.one("SELECT status FROM tasks WHERE id=?", task_id)
        if not task or task["status"] != "awaiting_approval":
            return False
        self.db.update_task(task_id, status="queued", note="", not_before=0)
        return True

    async def cancel(self, task_id: int) -> bool:
        task = self.db.one("SELECT status FROM tasks WHERE id=?", task_id)
        if not task or task["status"] not in ACTIVE:
            return False
        self.db.update_task(task_id, status="cancelled", finished=time.time())
        if runner := self.running.get(task_id):
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)
        return True

    def log_path(self, task_id: int) -> Path:
        return self.cfg.data / "logs" / f"task-{task_id}.log"

    def step(self):
        """Start at most one eligible task. One agent per workspace."""
        if self.stopping or len(self.running) >= self.cfg.max_agents:
            return
        busy = {r["workspace"] for r in self.db.all("SELECT workspace FROM tasks WHERE status='running'")}
        queued = self.db.all("SELECT * FROM tasks WHERE status='queued' AND not_before<=? ORDER BY priority DESC, id",
                             time.time())
        task = next((t for t in queued if t["workspace"] not in busy), None)
        if not task:
            self.blocked = ""
            return
        self.blocked = self.guard.blocked_reason(self.guard.sample())
        if self.blocked:
            return
        self.db.update_task(task["id"], status="running", started=time.time(), attempts=task["attempts"] + 1,
                            note="")
        task["attempts"] += 1
        runner = asyncio.create_task(self.execute(task))
        self.running[task["id"]] = runner
        runner.add_done_callback(lambda _, i=task["id"]: self.running.pop(i, None))

    async def execute(self, task: dict):
        tid, owned = task["id"], None
        path = self.log_path(tid)
        path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + task["timeout"]
        try:
            run = agents.prepare(self.cfg, task["agent"], task["prompt"], task["workspace"], task["route"])
            with open(path, "ab") as out:
                for argv in run.commands:
                    owned = await Owned.start(argv, task["workspace"], run.env, out, self.cfg)
                    low = 0
                    while True:
                        try:
                            code = await asyncio.wait_for(owned.proc.wait(), self.tick)
                            break
                        except asyncio.TimeoutError:
                            pass
                        if time.monotonic() > deadline:
                            return self.fail(task, "timeout")
                        low = low + 1 if self.guard.critical(self.guard.sample()) else 0
                        if low >= 3:  # sustained, not a single spike
                            return self.db.update_task(
                                tid, status="queued", attempts=task["attempts"] - 1, not_before=time.time() + 60,
                                note="deferred: critically low RAM")
                    await owned.stop()  # clean up anything the agent left running
                    owned = None
                    if code != 0:
                        return self.fail(task, f"exit code {code}")
            self.db.update_task(tid, status="done", finished=time.time())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("task failed")
            self.fail(task, self.cfg.redact(str(e)))
        finally:
            if owned:
                await owned.stop()

    def fail(self, task: dict, note: str):
        if task["attempts"] < task["max_attempts"]:
            self.db.update_task(task["id"], status="queued", note=f"retrying after {note}",
                                not_before=time.time() + min(30 * 2 ** (task["attempts"] - 1), 900))
        else:
            self.db.update_task(task["id"], status="failed", note=note, finished=time.time())

    async def loop(self):
        while True:
            try:
                self.step()
            except Exception:
                log.exception("scheduler error")
            await asyncio.sleep(self.tick)

    def start(self):
        self.recover()
        self.loop_task = asyncio.create_task(self.loop())

    async def shutdown(self):
        self.stopping = True
        if self.loop_task:
            self.loop_task.cancel()
        for tid, runner in list(self.running.items()):
            self.db.update_task(tid, status="awaiting_approval", note="stopped with the Hub; approve to re-run")
            runner.cancel()
        await asyncio.gather(*self.running.values(), return_exceptions=True)
