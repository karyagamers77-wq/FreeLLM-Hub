# FreeLLM-Hub

A small local hub for Windows (CPU only, no GPU/WSL/local LLM): an OpenAI-compatible router over cloud
providers, a task queue that starts coding agents only when needed, a resource guard and a web dashboard.

**Free tiers are limited.** Each provider enforces request/token quotas and may change them, the model names,
or remove the tier. This is not unlimited free inference. Check each provider's terms, including how they
use your data, and whether using several keys/accounts is allowed.

## Install (Windows)

1. Install [Python 3.10+](https://www.python.org/downloads/) and [Node.js 20.19+](https://nodejs.org/).
2. Run `install.bat`.
3. Put at least one key in `.env` ([Groq](https://console.groq.com/keys),
   [Gemini](https://aistudio.google.com/apikey), [OpenRouter](https://openrouter.ai/keys)).
4. Run `start.bat` (keep the window open). The dashboard opens at http://127.0.0.1:8787.
5. `stop.bat` stops it, `diagnose.bat` prints what is installed and configured.

## Agents (optional, install the ones you want)

| Agent | Integration | Install | Note |
|---|---|---|---|
| Aider | CLI | `uv tool install --python 3.12 aider-chat` | edits files; auto-commit is off |
| OpenCode | CLI (`opencode run`) | `npm install -g opencode-ai` | |
| Cline | CLI | `npm install -g cline` | |
| Goose | CLI (`goose run`) | [release download](https://github.com/aaif-goose/goose/releases) | add to PATH |
| Hermes Agent | CLI (`hermes chat`) | [official instructions](https://github.com/NousResearch/hermes-agent) | |
| SWE-agent | `mini` (mini-swe-agent) | `uv tool install mini-swe-agent` | **Linux/macOS only**, disabled on Windows |

The full SWE-agent is not integrated: it needs a container runtime. The Cline VS Code extension is not
launched by the Hub; point it at the router yourself (below).

**Tested** end to end on Linux with a mock model (start, call the router, run a tool or edit, exit):
aider 0.86.2, opencode 1.19, cline 3.0.77, goose 1.64.0, hermes 0.19.0, mini-swe-agent 3.1.0.
Not tested with real providers. Windows results come only from the CI workflow; check its latest run.
Rerun with `python -m tests.e2e_agents` (spends no tokens).

## Use

Task Queue page: add a task, then **Approve** it. Each task runs in a folder under `workspaces\`.

Any OpenAI-compatible tool can also use the router: base URL `http://127.0.0.1:8787/v1`, API key from
`data\agent_token.txt`, model `code`, `fast`, `long`, or `provider/model`.

## Configure

- `providers.json`: providers, models and routes (fallback order). Restart after editing.
- `.env`: keys and limits, see `.env.example`. Limits changed on the Settings page override `.env`.

Router behaviour: keys rotate; 429 cools that key down (`Retry-After`, else exponential backoff; 1 h for
exhausted quota); rejected keys cool down 1 h; timeouts and 5xx move to the next provider. A stream that
breaks midway is reported, not retried. Fallback can switch models between turns of one agent run; most
tool-call histories carry over, but a provider may reject another's.

## Resource Guard

An agent starts only when free RAM and CPU are within limits, and is stopped (task re-queued) if free RAM
stays critical. Only the Hub's own process trees are ever stopped. On Windows each agent runs in a Job Object:
below-normal priority, CPU hard cap, committed-memory cap (allocations beyond it fail; not a physical RAM
reservation), and it dies if the Hub dies. On other systems only priority is lowered; there is no memory cap.

## Security: read this

- **Agents are not sandboxed.** An approved agent runs shell commands without asking, as your Windows user.
  The workspace is where it starts, not a wall: it can read other files, including `.env` and `data\`.
  Only run tasks and repositories you trust; use a separate low-privilege Windows account for isolation.
- Agents are not given provider keys in their environment. The router binds to localhost.
- Network access needs `HUB_HOST`; there is no TLS, so use a VPN or SSH tunnel.
- A looping agent can burn your quota until the task timeout (30 min default). Cancel it from the queue.

## Development

`pip install -r requirements-dev.txt && python -m pytest`; dashboard: `cd dashboard && npm run dev`.
Layout: `hub/` (router, tasks, guard, agents, db, app), `dashboard/`, `tests/`.
