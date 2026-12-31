"""Configuration: .env + providers.json. Secrets live only in the environment."""
import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def _token(path: Path) -> str:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(32))
        path.chmod(0o600)  # no-op on Windows; the folder's ACL applies there
    return path.read_text().strip()


@dataclass
class Provider:
    name: str
    base_url: str
    models: list[str]
    key_env: str = ""  # empty = the provider needs no key
    stream_usage: bool = False

    @property
    def keys(self) -> list[str]:
        if not self.key_env:
            return [""]
        return [k.strip() for k in os.environ.get(self.key_env, "").split(",") if k.strip()]


@dataclass
class Settings:
    data: Path
    workspaces: Path
    host: str = "127.0.0.1"
    port: int = 8787
    providers: dict[str, Provider] = field(default_factory=dict)
    routes: dict[str, list[str]] = field(default_factory=dict)
    timeout: float = 120
    max_cpu: float = 80
    min_free_mb: int = 2048
    critical_free_mb: int = 800
    agent_mem_mb: int = 4096
    agent_cpu_percent: int = 60
    max_agents: int = 1
    admin_token: str = ""
    agent_token: str = ""

    def secret_env_names(self) -> set[str]:
        return {p.key_env for p in self.providers.values()} | {"HUB_TOKEN", "HUB_AGENT_TOKEN"}

    def secret_values(self) -> list[str]:
        keys = [k for p in self.providers.values() for k in p.keys]
        return [s for s in [*keys, self.admin_token, self.agent_token] if len(s) >= 8]

    def redact(self, text: str) -> str:
        for secret in self.secret_values():
            text = text.replace(secret, "***")
        return text


def load(root: Path = ROOT) -> Settings:
    load_env(root / ".env")
    env = os.environ.get
    data = Path(env("HUB_DATA_DIR") or root / "data").resolve()
    cfg = json.loads(Path(env("HUB_PROVIDERS_FILE") or root / "providers.json").read_text("utf-8"))
    s = Settings(
        data=data,
        workspaces=Path(env("HUB_WORKSPACES") or root / "workspaces").resolve(),
        host=env("HUB_HOST", "127.0.0.1"),
        port=int(env("HUB_PORT", "8787")),
        providers={p["name"]: Provider(**p) for p in cfg["providers"]},
        routes=cfg["routes"],
        timeout=float(env("HUB_TIMEOUT", "120")),
        max_cpu=float(env("HUB_MAX_CPU", "80")),
        min_free_mb=int(env("HUB_MIN_FREE_MB", "2048")),
        critical_free_mb=int(env("HUB_CRITICAL_FREE_MB", "800")),
        agent_mem_mb=int(env("HUB_AGENT_MEM_MB", "4096")),
        agent_cpu_percent=int(env("HUB_AGENT_CPU_PERCENT", "60")),
        max_agents=int(env("HUB_MAX_AGENTS", "1")),
    )
    s.data.mkdir(parents=True, exist_ok=True)
    s.workspaces.mkdir(parents=True, exist_ok=True)
    s.admin_token = env("HUB_TOKEN") or _token(s.data / "token.txt")
    s.agent_token = env("HUB_AGENT_TOKEN") or _token(s.data / "agent_token.txt")
    return s
