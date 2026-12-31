"""Resource Guard. It only ever touches processes the Hub itself started."""
import asyncio
import os
import signal
import subprocess
import sys

import psutil

from .config import Settings

WINDOWS = sys.platform == "win32"
if WINDOWS:
    from . import winjob


class Guard:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.cpu()  # first call only primes the counter

    @staticmethod
    def cpu() -> float:
        try:
            return psutil.cpu_percent()
        except PermissionError:  # Android hides /proc/stat: the CPU limit is inactive there
            return 0.0

    def sample(self) -> dict:
        mem = psutil.virtual_memory()
        return {"cpu": self.cpu(), "ram_total_mb": mem.total >> 20,
                "ram_used_mb": (mem.total - mem.available) >> 20, "ram_free_mb": mem.available >> 20}

    def blocked_reason(self, s: dict) -> str:
        if s["ram_free_mb"] < self.cfg.min_free_mb:
            return f"free RAM {s['ram_free_mb']} MB < {self.cfg.min_free_mb} MB"
        if s["cpu"] > self.cfg.max_cpu:
            return f"CPU {s['cpu']:.0f}% > {self.cfg.max_cpu:.0f}%"
        return ""

    def critical(self, s: dict) -> bool:
        return s["ram_free_mb"] < self.cfg.critical_free_mb


class Owned:
    """A child process tree created by the Hub.

    Windows: Job Object (below-normal priority, commit-memory cap, CPU hard cap,
    dies with the Hub). Elsewhere (dev only): own process group + nice.
    """

    def __init__(self, proc, job=None):
        self.proc, self.job = proc, job

    @classmethod
    async def start(cls, argv, cwd, env, stdout, cfg: Settings) -> "Owned":
        kwargs = dict(cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.STDOUT)
        if not WINDOWS:
            proc = await asyncio.create_subprocess_exec(*argv, start_new_session=True, **kwargs)
            try:
                os.setpriority(os.PRIO_PROCESS, proc.pid, 10)
            except OSError:
                pass  # it may already have exited
            return cls(proc)
        job = winjob.create(cfg.agent_mem_mb, cfg.agent_cpu_percent)
        try:
            # Start suspended so no grandchild can escape before the job is assigned.
            proc = await asyncio.create_subprocess_exec(
                *argv, creationflags=winjob.CREATE_SUSPENDED | subprocess.BELOW_NORMAL_PRIORITY_CLASS
                | subprocess.CREATE_NO_WINDOW, **kwargs)
            try:
                winjob.assign_and_resume(job, proc.pid)
            except OSError:
                proc.kill()
                raise
        except BaseException:
            winjob.close(job)
            raise
        return cls(proc, job)

    async def stop(self):
        """Kill the whole tree we created, including leftovers of an exited parent."""
        if WINDOWS:
            if self.job:
                winjob.terminate(self.job)
                winjob.close(self.job)
                self.job = None
        else:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        await self.proc.wait()
