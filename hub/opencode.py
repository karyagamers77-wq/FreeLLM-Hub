"""OpenCode configuration: Hub provider, concise-answer rules and Roblox Studio MCP."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import psutil

from .config import Settings

CONCISE = """Save tokens:
- Answer briefly, in the user's language. No preamble, no repeating the question, no recap.
- Write the shortest code that gives the same result and stays readable; reuse what exists.
  Never drop input validation, error handling or security to make it shorter.
- Edit only the lines that change; do not reprint whole files. Read only what you need.
"""

ROBLOX_NOTE = """Roblox Studio is connected through MCP (the Roblox_Studio tools). Work directly in the open place;
start with list_roblox_studios. Ask before deleting things that already exist.
"""

ROLES = {
    "coding": "Write and fix Luau scripts.",
    "layar": "Control the game view: take screenshots, move the character, use keyboard and mouse in Studio.",
    "model3d": "Create meshes, materials and models.",
    "animasi": "Create animations (at most 10 seconds per clip) and wire them up.",
    "item": "Create complete items and Tools including their scripts.",
    "tester": "Playtest, read the console, report bugs with their cause. Do not edit unless asked.",
}


def roblox_command() -> list[str] | None:
    """Command for Studio's MCP server, or None when Roblox Studio is not running."""
    if forced := os.environ.get("HUB_ROBLOX_MCP"):  # also used by tests
        return ["cmd.exe", "/c", forced] if sys.platform == "win32" else [forced]
    if sys.platform != "win32":
        return None
    launcher = Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "mcp.bat"
    running = any(p.info["name"] == "RobloxStudioBeta.exe" for p in psutil.process_iter(["name"]))
    return ["cmd.exe", "/c", str(launcher)] if running and launcher.exists() else None


def roblox_studios(command: list[str], timeout: float = 20) -> str | None:
    """Really connect to the MCP server. Returns its list of open Studios, or None if it does not answer."""
    messages = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                     "clientInfo": {"name": "freellm", "version": "1"}}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": {"name": "list_roblox_studios", "arguments": {}}},
    ]
    try:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    timer = threading.Timer(timeout, proc.kill)  # our own probe process only
    timer.start()
    try:
        for message in messages:
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        proc.stdin.flush()
        for line in proc.stdout:
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if reply.get("id") == 2:
                content = reply.get("result", {}).get("content", [])
                return " ".join(c.get("text", "") for c in content).strip() if content else None
    except OSError:
        pass
    finally:
        timer.cancel()
        proc.kill()
        proc.wait()
    return None


def write_config(cfg: Settings, home: Path, models: list[str], default: str, v1: bool) -> dict[str, str]:
    """Write opencode.json into `home` and return the env vars that make OpenCode use it."""
    home.mkdir(parents=True, exist_ok=True)
    roblox = roblox_command()
    rules = home / "rules.md"
    rules.write_text(CONCISE + (ROBLOX_NOTE if roblox else ""), encoding="utf-8")
    conf = {
        "$schema": "https://opencode.ai/config.json",
        "model": f"hub/{default}",
        "instructions": [rules.as_posix()],
        "provider": {"hub": {"npm": "@ai-sdk/openai-compatible", "name": "FreeLLM-Hub",
                             "options": {"baseURL": f"http://127.0.0.1:{cfg.port}/v1",
                                         "apiKey": "{env:HUB_AGENT_KEY}"},
                             "models": {m: {"name": m} for m in models}}},
    }
    if "fast" in models:
        conf["small_model"] = "hub/fast"
    if roblox:
        server = {"Roblox_Studio": {"type": "local", "command": roblox}}
        conf["mcp"] = server if v1 else {"servers": server}
        conf["agent"] = {name: {"mode": "primary", "description": task,
                                "prompt": f"{task}\n{ROBLOX_NOTE}{CONCISE}"} for name, task in ROLES.items()}
    path = home / "opencode.json"
    path.write_text(json.dumps(conf, indent=1), encoding="utf-8")
    return {"OPENCODE_CONFIG": str(path), "HUB_AGENT_KEY": cfg.agent_token}


def is_v1(exe: list[str]) -> bool:
    """1.x and 2.x differ: 2.x needs --standalone (its shared service would not see our env) and mcp.servers."""
    version = subprocess.run([*exe, "--version"], capture_output=True, text=True, timeout=60).stdout
    return version.strip().lstrip("v").startswith("1.")
