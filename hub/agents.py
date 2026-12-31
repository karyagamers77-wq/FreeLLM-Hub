"""Agent adapters. Each builds the command for one headless run through the Hub."""
import json
import os
import re
import shlex
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import opencode
from .config import Settings

WINDOWS = sys.platform == "win32"


@dataclass
class Run:
    commands: list[list[str]]  # run in order; stop at the first failure
    env: dict[str, str]


@dataclass
class Agent:
    name: str
    binary: str
    kind: str
    build: Callable
    install: str
    note: str = ""
    windows: bool = True


def resolve(binary: str) -> list[str] | None:
    """Find a CLI. Windows npm shims (.cmd) are unwrapped so prompts never pass through cmd.exe."""
    override = os.environ.get("HUB_BIN_" + binary.upper().replace("-", "_"))
    path = override or shutil.which(binary)
    if not path or not os.path.exists(path):
        return None
    if not path.lower().endswith((".cmd", ".bat")):
        return [path]
    text = Path(path).read_text(errors="ignore")
    for rel in reversed(re.findall(r'"%(?:dp0%|~dp0)\\?([^"]+)"', text)):
        target = Path(path).parent / rel.replace("\\", "/")
        if target.name.lower() == "node.exe" or not target.exists():
            continue
        if target.suffix.lower() == ".exe":
            return [str(target)]
        node = shutil.which("node")
        return [node, str(target)] if node else None
    return None


def _opencode(cfg, exe, prompt, ws, route, url, home):
    v1 = opencode.is_v1(exe)
    env = opencode.write_config(cfg, home, [route], route, v1)
    return Run([[*exe, "run", *([] if v1 else ["--standalone"]), "--model", f"hub/{route}", "--auto", "--", prompt]], env)


def _aider(cfg, exe, prompt, ws, route, url, home):
    return Run([[*exe, "--model", f"openai/{route}", f"--message={prompt}", "--yes-always", "--no-auto-commits",
                 "--no-check-update", "--no-show-model-warnings", "--analytics-disable", "--no-gitignore",
                 "--no-pretty", "--no-suggest-shell-commands"]],
               {"OPENAI_API_BASE": url, "OPENAI_API_KEY": cfg.agent_token})


def _goose(cfg, exe, prompt, ws, route, url, home):
    roblox = opencode.roblox_command()
    # Goose splits this like a shell, so Windows paths need forward slashes and quoting.
    extension = ["--with-extension", "Roblox_Studio:" + shlex.join(c.replace("\\", "/") for c in roblox)] if roblox else []
    return Run([[*exe, "run", "--no-session", *extension, f"--text={prompt}"]],
               {"GOOSE_PROVIDER": "openai", "GOOSE_MODEL": route, "OPENAI_HOST": url.removesuffix("/v1"),
                "OPENAI_API_KEY": cfg.agent_token, "GOOSE_MODE": "auto", "GOOSE_DISABLE_KEYRING": "1",
                "GOOSE_PATH_ROOT": str(home)})


def _cline(cfg, exe, prompt, ws, route, url, home):
    dirs = ["--config", str(home / "config"), "--data-dir", str(home / "data")]
    roblox = opencode.roblox_command()
    settings = home / "data" / "settings"
    settings.mkdir(parents=True, exist_ok=True)
    servers = {"Roblox_Studio": {"transport": {"type": "stdio", "command": roblox[0], "args": roblox[1:]}}} if roblox else {}
    (settings / "cline_mcp_settings.json").write_text(json.dumps({"mcpServers": servers}))  # Hub-private dir
    return Run([[*exe, "auth", "--provider", "openai-compatible", "--apikey", cfg.agent_token,
                 "--modelid", route, "--baseurl", url, *dirs],
                [*exe, *dirs, "-P", "openai-compatible", "-m", route, "-c", ws, "--auto-approve", "true",
                 "--", prompt]], {"CLINE_TRUST_WORKSPACE": "1"})  # the user approved this workspace


def _hermes(cfg, exe, prompt, ws, route, url, home):
    conf = {"model": {"provider": "custom", "default": route, "base_url": url, "api_key": "${HUB_AGENT_KEY}"}}
    if roblox := opencode.roblox_command():  # needs Hermes' MCP extra
        conf["mcp_servers"] = {"Roblox_Studio": {"command": roblox[0], "args": roblox[1:], "env": {
            "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", "")}}}
    (home / "config.yaml").write_text(json.dumps(conf))  # JSON is valid YAML
    return Run([[*exe, "chat", "--yolo", "-Q", f"--query={prompt}"]],
               {"HERMES_HOME": str(home), "HUB_AGENT_KEY": cfg.agent_token})


def _mini(cfg, exe, prompt, ws, route, url, home):
    return Run([[*exe, "--yolo", "--exit-immediately", "--model", f"openai/{route}", f"--task={prompt}",
                 "--output", str(home / "trajectory.json"), "-c", "mini.yaml",
                 "-c", f"model.model_kwargs.api_base={url}", "-c", "model.context_window=128000"]],
               {"OPENAI_API_KEY": cfg.agent_token, "MSWEA_CONFIGURED": "true",
                "MSWEA_COST_TRACKING": "ignore_errors", "MSWEA_GLOBAL_CONFIG_DIR": str(home)})


def _antigravity(cfg, exe, prompt, ws, route, url, home):
    # Signs in with the user's Google account; it has no custom endpoint, so the router and route are unused.
    return Run([[*exe, "--dangerously-skip-permissions", f"--print={prompt}"]], {})


AGENTS = {a.name: a for a in [
    Agent("opencode", "opencode", "CLI", _opencode, "npm install -g opencode-ai"),
    Agent("hermes", "hermes", "CLI", _hermes, "See https://github.com/NousResearch/hermes-agent"),
    Agent("aider", "aider", "CLI", _aider, "uv tool install --python 3.12 aider-chat"),
    Agent("goose", "goose", "CLI", _goose, "Download the CLI from https://github.com/aaif-goose/goose/releases"),
    Agent("cline", "cline", "CLI (VS Code extension: configure by hand)", _cline, "npm install -g cline"),
    Agent("swe-agent", "mini", "CLI (mini-swe-agent)", _mini, "uv tool install mini-swe-agent",
          "Runs bash commands: Linux/macOS only, so disabled on Windows.", windows=False),
    Agent("antigravity", "agy", "CLI (own Google login, bypasses the router)", _antigravity,
          "See https://antigravity.google/docs/getting-started/", "Run `agy` once and sign in before the first task."),
]}


def status() -> list[dict]:
    out = []
    for a in AGENTS.values():
        supported = a.windows or not WINDOWS
        out.append({"name": a.name, "kind": a.kind, "install": a.install, "note": a.note,
                    "installed": supported and resolve(a.binary) is not None, "supported": supported})
    return out


def prepare(cfg: Settings, name: str, prompt: str, workspace: str, route: str) -> Run:
    agent = AGENTS[name]
    if WINDOWS and not agent.windows:
        raise RuntimeError(f"{name} is not supported on Windows")
    exe = resolve(agent.binary)
    if not exe:
        raise RuntimeError(f"{name} is not installed. {agent.install}")
    home = cfg.data / "agents" / name
    home.mkdir(parents=True, exist_ok=True)
    url = f"http://127.0.0.1:{cfg.port}/v1"
    run = agent.build(cfg, exe, prompt, workspace, route, url, home)
    hidden = cfg.secret_env_names()
    base = {k: v for k, v in os.environ.items() if k not in hidden}  # agents never get provider keys
    run.env = {**base, "PYTHONUTF8": "1", "PWD": workspace,  # some CLIs trust PWD over the real cwd
           "NO_PROXY": "127.0.0.1,localhost",
               "no_proxy": "127.0.0.1,localhost", **run.env}
    return run
