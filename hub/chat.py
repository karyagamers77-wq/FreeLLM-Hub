"""`freellm`: terminal chat (OpenCode's UI) through the Hub. No web page needed."""
import os
import subprocess
import sys
import time

import httpx

from . import agents, opencode
from .config import ROOT, Settings


def _up(cfg: Settings) -> bool:
    try:
        httpx.get(f"http://127.0.0.1:{cfg.port}/v1/models", trust_env=False, timeout=2,
                  headers={"Authorization": f"Bearer {cfg.agent_token}"}).raise_for_status()
        return True
    except httpx.HTTPError:
        return False


def _start_hub(cfg: Settings) -> subprocess.Popen:
    detach = ({"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32"
              else {"start_new_session": True})  # Ctrl+C in the chat must not kill the router
    proc = subprocess.Popen([sys.executable, "-m", "hub"], cwd=ROOT, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach)
    for _ in range(150):
        if _up(cfg):
            return proc
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    proc.kill()
    raise RuntimeError(f"Hub did not start, see {cfg.data / 'logs' / 'hub.log'}")


def chat(cfg: Settings, args: list[str]) -> int:
    exe = agents.resolve("opencode")
    if not exe:
        print("OpenCode is not installed: npm install -g opencode-ai  (Termux: bash install-agents.sh)")
        return 1
    roblox = opencode.roblox_command()
    if roblox:
        studios = opencode.roblox_studios(roblox)
        print(f"Roblox Studio: TERHUBUNG ({studios[:200]})" if studios is not None else
              "Roblox Studio: terbuka tapi belum terhubung. Di Assistant > Manage MCP Servers, "
              "aktifkan 'Enable Studio as MCP server'.")
    else:
        print("Roblox Studio: tidak terdeteksi (buka Studio dulu, lalu jalankan freellm lagi)")
    ready = [p.name for p in cfg.providers.values() if p.key_env and p.keys]
    print("API key: " + (", ".join(ready) if ready else "BELUM ADA - ketik: freellm keys"))

    started = None if _up(cfg) else _start_hub(cfg)
    try:
        v1 = opencode.is_v1(exe)
        env = opencode.write_config(cfg, cfg.data / "chat", list(cfg.routes), "code", v1)
        hidden = cfg.secret_env_names()
        env = {**{k: v for k, v in os.environ.items() if k not in hidden}, "PWD": os.getcwd(),
               "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", **env}
        flag = [] if v1 else ["--standalone"]
        if args[:1] == ["run"]:  # one-shot: freellm run "..."
            args = ["run", *flag, "--auto", *args[1:]]
        else:
            args = [*flag, *args]
        return subprocess.call([*exe, *args], env=env)
    finally:
        if started:
            try:
                httpx.post(f"http://127.0.0.1:{cfg.port}/api/shutdown", trust_env=False, timeout=5,
                           headers={"Authorization": f"Bearer {cfg.admin_token}"})
                started.wait(15)
            except (httpx.HTTPError, subprocess.TimeoutExpired):
                started.kill()


def edit_keys() -> int:
    editor = "notepad" if sys.platform == "win32" else os.environ.get("EDITOR", "nano")
    return subprocess.call([editor, str(ROOT / ".env")])
