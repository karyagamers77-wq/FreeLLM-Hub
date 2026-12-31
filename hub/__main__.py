"""python -m hub [start|stop|diagnose|chat]"""
import json
import logging
import logging.handlers
import shutil
import sys
import threading
import webbrowser

import httpx
import uvicorn

from . import agents
from .config import load
from .guard import Guard


class JsonLines(logging.Formatter):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg

    def format(self, r):
        entry = {"ts": r.created, "level": r.levelname, "logger": r.name, "msg": r.getMessage(),
                 **getattr(r, "data", {})}
        if r.exc_info:
            entry["error"] = self.formatException(r.exc_info)
        return self.cfg.redact(json.dumps(entry))


def setup_logging(cfg):
    (cfg.data / "logs").mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(cfg.data / "logs" / "hub.log", maxBytes=5_000_000,
                                                   backupCount=3, encoding="utf-8")
    handler.setFormatter(JsonLines(cfg))
    logging.basicConfig(level=logging.INFO, handlers=[handler, logging.StreamHandler()])
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main(argv):
    command = argv[0] if argv else "start"
    if argv[:2] == ["chat", "keys"]:
        from .chat import edit_keys
        return edit_keys()
    cfg = load()
    local = f"http://127.0.0.1:{cfg.port}"
    auth = {"Authorization": f"Bearer {cfg.admin_token}"}
    if command == "chat":
        from .chat import chat
        return chat(cfg, argv[1:])
    if command == "stop":
        try:
            httpx.post(local + "/api/shutdown", headers=auth, timeout=10, trust_env=False).raise_for_status()
            print("Stopping FreeLLM-Hub.")
        except httpx.HTTPError as e:
            print(f"Could not stop (is it running?): {e}")
            return 1
    elif command == "diagnose":
        print(f"Python {sys.version.split()[0]} on {sys.platform}; node: {shutil.which('node') or 'missing'}")
        print(f"Resources: {Guard(cfg).sample()}")
        for p in cfg.providers.values():
            print(f"Provider {p.name}: " + (f"{len(p.keys)} key(s) from {p.key_env}" if p.key_env else "no key needed"))
        for a in agents.status():
            print(f"Agent {a['name']}: " + ("installed" if a["installed"] else
                  "not installed" if a["supported"] else "not supported on this OS"))
        try:
            httpx.get(local + "/api/status", headers=auth, timeout=5, trust_env=False).raise_for_status()
            print("Hub: running")
        except httpx.HTTPError:
            print("Hub: not running")
    elif command == "start":
        from .app import create_app
        setup_logging(cfg)
        if cfg.host not in ("127.0.0.1", "localhost"):
            if len(cfg.admin_token) < 24:
                print("Refusing to listen on the network with a token shorter than 24 characters.")
                return 1
            print("WARNING: listening on the network without TLS. Use a VPN or SSH tunnel.")
        app = create_app(cfg)
        server = uvicorn.Server(uvicorn.Config(app, host=cfg.host, port=cfg.port, log_config=None,
                                               timeout_graceful_shutdown=5))
        app.state.server = server
        print(f"FreeLLM-Hub on {local}  (dashboard token: {cfg.data / 'token.txt'} or HUB_TOKEN)")
        if "--open" in argv:  # token goes in the URL fragment, which is never sent to the server
            threading.Timer(1.5, webbrowser.open, [f"{local}/#token={cfg.admin_token}"]).start()
        server.run()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
