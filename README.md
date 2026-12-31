# FreeLLM-Hub

A small local hub for Windows (CPU only, no GPU/WSL/local LLM): an OpenAI-compatible router over cloud
providers, a task queue that starts coding agents only when needed, a resource guard and a web dashboard.

**Free tiers are limited.** Each provider enforces request/token quotas and may change them, the model names,
or remove the tier. This is not unlimited free inference. Check each provider's terms, including how they
use your data, and whether using several keys/accounts is allowed.

## Terminal chat (like OpenCode, no web page)

Windows (CMD or PowerShell):

```
powershell -c "irm https://raw.githubusercontent.com/karyagamers77-wq/FreeLLM-Hub/main/install.ps1 | iex"
```

Termux:

```sh
pkg install -y git && git clone https://github.com/karyagamers77-wq/FreeLLM-Hub.git && cd FreeLLM-Hub && bash termux.sh && bash install-agents.sh
```

Then, in a new terminal: `freellm keys` (add at least one API key), and `freellm` in your project folder.
The router starts and stops with the chat. `/models` switches route, `Ctrl+C` quits.

**Roblox Studio** (Windows, same PC): enable once in Studio: Assistant > Manage MCP Servers >
*Enable Studio as MCP server*. Open Studio before `freellm`; it then connects automatically, prints
`TERHUBUNG`, and `Tab` switches between the roles coding, layar, model3d, animasi, item and tester.
Task Queue runs of OpenCode, Cline, Goose and Hermes get the same connection (Hermes needs its MCP extra:
`pip install mcp` in its environment). Aider and mini-swe-agent have no MCP support here.
Tested with a stand-in MCP server, not with real Roblox Studio. It works with OpenCode 1.x (what npm installs);
OpenCode 2.x did not offer the Studio tools to the model in our test. Screenshot work needs a model that reads images.

Answers and code are kept short by instructions given to the model; how well it follows them depends on the model.

## Install (Windows)

1. Install [Python 3.10+](https://www.python.org/downloads/) and [Node.js 20.19+](https://nodejs.org/).
2. Run `install.bat`.
3. Put at least one key in `.env` ([Groq](https://console.groq.com/keys),
   [Gemini](https://aistudio.google.com/apikey), [OpenRouter](https://openrouter.ai/keys)).
4. Run `start.bat` (keep the window open). The dashboard opens at http://127.0.0.1:8787.
5. `stop.bat` stops it, `diagnose.bat` prints what is installed and configured.

## Android (Termux)

Install Termux from F-Droid, then:

```sh
pkg install -y git
git clone https://github.com/karyagamers77-wq/FreeLLM-Hub.git
cd FreeLLM-Hub
bash termux.sh
.venv/bin/python -m hub
```

Open http://127.0.0.1:8787 and paste the token from `cat data/token.txt`. Keys go in `.env` (`nano .env`).
Agents: `bash install-agents.sh` installs OpenCode (tested in a Termux container with a mock model).
The other agents are not available on Android, and the CPU limit is
inactive where Android hides CPU statistics.

## Without an API key

The last fallback in every route is Pollinations' anonymous endpoint, so short chats work with no key.
It is very limited (about one reply per 45 s, 16,000-character prompts), so coding agents will fail on it.
Prompts are sent to that third party; do not send private code. Remove it from `providers.json` to disable.
A free Groq, Gemini or OpenRouter key is much better.

## Agents (optional, install the ones you want)

| Agent | Integration | Install | Note |
|---|---|---|---|
| Aider | CLI | `uv tool install --python 3.12 aider-chat` | edits files; auto-commit is off |
| OpenCode | CLI (`opencode run`) | `npm install -g opencode-ai` | |
| Cline | CLI | `npm install -g cline` | |
| Goose | CLI (`goose run`) | [release download](https://github.com/aaif-goose/goose/releases) | add to PATH |
| Hermes Agent | CLI (`hermes chat`) | [official instructions](https://github.com/NousResearch/hermes-agent) | |
| SWE-agent | `mini` (mini-swe-agent) | `uv tool install mini-swe-agent` | **Linux/macOS only**, disabled on Windows |
| Antigravity | CLI (`agy -p`) | [official instructions](https://antigravity.google/docs/getting-started/) | **does not use the router**: run `agy` once to sign in; uses your Google quota; untested |

The full SWE-agent is not integrated: it needs a container runtime. The Cline VS Code extension is not
launched by the Hub; point it at the router yourself (below).

**Tested** end to end on Linux with a mock model (start, call the router, run a tool or edit, exit):
aider 0.86.2, opencode 1.19, cline 3.0.77, goose 1.64.0, hermes 0.19.0, mini-swe-agent 3.1.0.
Not tested with real providers. Windows results come only from the CI workflow; check its latest run.
Rerun with `python -m tests.e2e_agents` (spends no tokens).

On Windows, `install-agents.bat` installs OpenCode, Cline and Aider in one step.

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
