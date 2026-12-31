"""Run every installed agent CLI through a real Hub against the mock provider.

python -m tests.e2e_agents [agent ...]     (no API tokens are spent)
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

from hub import agents

ROOT = Path(__file__).resolve().parent.parent


def main(names):
    roblox = "--roblox" in names  # also require that the model is offered the (fake) Roblox MCP tool
    names = [n for n in names if n != "--roblox"]
    tmp = Path(tempfile.mkdtemp())
    (tmp / "providers.json").write_text(json.dumps({
        "providers": [{"name": "mock", "base_url": "http://127.0.0.1:8799/v1", "key_env": "MOCK_KEY", "models": ["m"]}],
        "routes": {"code": ["mock/m"]}}))
    env = {**os.environ, "MOCK_KEY": "mock-key-123456", "HUB_PROVIDERS_FILE": str(tmp / "providers.json"),
           "HUB_DATA_DIR": str(tmp / "data"), "HUB_WORKSPACES": str(tmp / "ws"), "HUB_PORT": "8798",
           "HUB_TOKEN": "e2e-admin-token-1234567890", "HUB_MIN_FREE_MB": "256", "HUB_MAX_CPU": "100",
           "HUB_AGENT_MEM_MB": "0"}
    if roblox:
        fake = ROOT / "tests" / "fake_roblox_mcp.py"
        if sys.platform == "win32":
            (tmp / "mcp.bat").write_text(f'@"{sys.executable}" "{fake}"\n')
            fake = tmp / "mcp.bat"
        else:  # Termux has no /usr/bin/env, so point the shebang at this interpreter
            script = tmp / "fake_mcp"
            script.write_text(f"#!{sys.executable}\n" + fake.read_text())
            script.chmod(0o755)
            fake = script
        env["HUB_ROBLOX_MCP"] = str(fake)
    quiet = dict(cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs = [subprocess.Popen([sys.executable, "-m", "uvicorn", "tests.mock_provider:app", "--port", "8799"], **quiet),
             subprocess.Popen([sys.executable, "-m", "hub"], **quiet)]
    api = httpx.Client(base_url="http://127.0.0.1:8798", trust_env=False,
                       headers={"Authorization": "Bearer " + env["HUB_TOKEN"]})
    results = {}
    try:
        for _ in range(100):
            try:
                api.get("/api/status").raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        installed = [a["name"] for a in agents.status() if a["installed"] and a["name"] != "antigravity"]  # needs a Google login
        for name in names or installed:
            before = api.get("/api/status").json()["tokens"]["n"]
            tid = api.post("/api/tasks", json={"agent": name, "workspace": name, "timeout": 240,
                           "prompt": "Create the file hub-ok.txt containing hub-ok"}).json()["id"]
            api.post(f"/api/tasks/{tid}/approve")
            while (task := next(t for t in api.get("/api/tasks").json() if t["id"] == tid))["status"] in (
                    "queued", "running"):
                time.sleep(1)
            calls = api.get("/api/status").json()["tokens"]["n"] - before
            made = (tmp / "ws" / name / "hub-ok.txt").exists()
            results[name] = task["status"] == "done" and calls > 0 and made
            saw = httpx.get("http://127.0.0.1:8799/saw-roblox", trust_env=False).json()["saw"]
            if roblox:
                results[name] = results[name] and saw
                print(f"{name}: roblox_tools_offered={saw}")
            print(f"{name}: status={task['status']} model_calls={calls} file_created={made} {task['note']}")
            if not results[name]:
                print(api.get(f"/api/tasks/{tid}/log").json()["log"][-3000:])
        api.post("/api/shutdown")
        procs[1].wait(15)
    finally:
        for p in procs:
            p.kill()
    return 0 if results and all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
