"""`freellm run` against the mock model and a fake Roblox MCP server. python -m tests.e2e_chat"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

from tests import mock_provider

ROOT = Path(__file__).resolve().parent.parent


def main():
    tmp = Path(tempfile.mkdtemp())
    (tmp / "providers.json").write_text(json.dumps({
        "providers": [{"name": "mock", "base_url": "http://127.0.0.1:8797/v1", "models": ["m"]}],
        "routes": {"code": ["mock/m"], "fast": ["mock/m"]}}))
    fake = ROOT / "tests" / "fake_roblox_mcp.py"
    if sys.platform == "win32":
        (tmp / "mcp.bat").write_text(f'@"{sys.executable}" "{fake}"\n')
        fake = tmp / "mcp.bat"
    else:  # Termux has no /usr/bin/env, so point the shebang at this interpreter
        script = tmp / "fake_mcp"
        script.write_text(f"#!{sys.executable}\n" + fake.read_text())
        script.chmod(0o755)
        fake = script
    threading.Thread(target=uvicorn.run, args=(mock_provider.app,), kwargs={"port": 8797, "log_level": "error"},
                     daemon=True).start()
    time.sleep(1)
    env = {**os.environ, "HUB_PROVIDERS_FILE": str(tmp / "providers.json"), "HUB_DATA_DIR": str(tmp / "data"),
           "HUB_WORKSPACES": str(tmp / "ws"), "HUB_PORT": "8796", "HUB_ROBLOX_MCP": str(fake)}
    work = tmp / "project"
    work.mkdir()
    out = subprocess.run([sys.executable, str(ROOT / "freellm.py"), "run", "Create hub-ok.txt containing hub-ok"],
                         cwd=work, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         stdin=subprocess.DEVNULL, timeout=300)
    seen = json.dumps(mock_provider.SEEN)
    checks = {"exit 0": out.returncode == 0, "connected message": "TERHUBUNG (FakePlace)" in out.stdout,
              "file created in current folder": (work / "hub-ok.txt").exists(),
              "model saw Roblox tools": '"Roblox_Studio_list_roblox_studios"' in seen,
              "model got short-answer rules": "Save tokens" in seen}
    if "com.termux" in sys.prefix:  # no Studio on Android; OpenCode 2.x there did not offer the MCP tools
        del checks["model saw Roblox tools"]
    print("\n".join(f"{'ok  ' if ok else 'FAIL'} {name}" for name, ok in checks.items()))
    if not all(checks.values()):
        print(out.stdout[-3000:], out.stderr[-3000:])
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
