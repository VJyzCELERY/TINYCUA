# TINYCUA

TinyCUA is a local, web-based agent harness built for small language models.
It decomposes *context exposure*: a persistent **main agent** talks to you and
controls long-running **workers**; inside each worker an **Information Digester** plans and
judges while focused subagents (Fact Finders, Task Analyzer, Task Assessor,
Task Executor, Result Reviewer) each see only the goal and their own brief.

> Status: beta. Loopback only, no authentication.

## Prerequisites

| Requirement | Used for |
|---|---|
| Linux, Python 3.12+ and [uv](https://docs.astral.sh/uv/) | Runtime, server, CLI |
| Node.js and npm | Building the web UI |
| bubblewrap (`bwrap`) with unprivileged user namespaces and overlay support | Sandbox for every worker role; without it no worker can start |
| Xvfb | Per-session virtual display for the screen (CUA) tools |
| An OpenAI-compatible chat completions endpoint | The model, e.g. a local llama.cpp `llama-server` or a LlaManager server |

On Debian/Ubuntu: `sudo apt install bubblewrap xvfb`.

On macOS (or anywhere without these), use Docker instead.

## Run in Docker

The image runs the server and web UI on Debian 13 with Xvfb and bubblewrap.
From the repository root:

```bash
docker compose up --build
```

Then open http://127.0.0.1:8765. The port is published on loopback only;
set `TINYCUA_PORT=8777` to use another host port.

- Data (database, sandboxes, Chromium) lives in the `tinycua-data` volume.
- `./workspace` is mounted at `/workspace`; use `/workspace/<project>` as a
  session's workdir. Set `TINYCUA_WORKSPACE=/path/to/dir` to mount another
  folder.
- Only files under `/workspace` exist on your computer. The web UI's ↗ editor
  links open them at the mounted folder; files elsewhere in the container (for
  example `/home/tinycua/...`) have no link and are lost when the container is
  recreated.
- A model server on the host is reachable as
  `http://host.docker.internal:<llm-port>/v1` in the model profile.
- The container runs with `seccomp=unconfined` and `apparmor=unconfined`
  because bubblewrap needs to create user and mount namespaces, which
  Docker's default profiles block.
- CLI: `docker compose exec tinycua tinycua sessions list`.

## Quickstart

### 1. Install the server and CLI

From the repository root:

```bash
uv tool install --editable ./src/tinycua-backend
```

This puts `tinycua-server` and `tinycua` on your `PATH`.

### 2. Build the web UI

```bash
cd src/tinycua-web
npm install
npm run build
```

### 3. Start the server

```bash
tinycua-server                  # http://127.0.0.1:8765
tinycua-server --port 8777      # if 8765 is already taken
```

When you change the port, pass the same URL to the CLI, e.g.
`tinycua --url http://127.0.0.1:8777 ...`.

### 4. Add a model profile

In the browser: open the server URL, then Settings, add a model profile, and
use "Fetch models" to pick a model. Or with the CLI (placeholders):

```bash
tinycua profiles add --name local \
  --base-url http://127.0.0.1:<llm-port>/v1 \
  --model <model-id> \
  --api-key <api-key-if-needed>
```

Set "Max context" to the model's context size in the web UI; compaction
starts at 60% of it.

### 5. Create a session

Each session has its own working directory. Without `--workdir`, one is
created under the data directory.

```bash
tinycua sessions create --title demo --workdir /path/to/project --mode ask
```

`ask` (default) asks you before real `bash`, `write`, `edit` and screen
input; `yolo` approves automatically. In the browser use "New session".

### 6. Send a task

CLI:

```bash
tinycua send <session-id> "Create hello.txt containing Hello" --wait
tinycua send <session-id> "Explain this project" --stream
tinycua agents <session-id>
tinycua approve <approval-id>     # in ask mode
```

Browser: pick the session, type in the chat box and press Enter. Watch the
agents, traces, file changes and the virtual screen in the side panel, and
approve or deny pending actions inline.

## Where data lives

Everything is under `$TINYCUA_DATA_DIR`, default `~/.local/share/tinycua`
(or `--data-dir`):

- `tinycua.db`: sessions, agents, transcripts, events, changes, approvals,
  settings and model profiles (including API keys).
- `blobs/`: file versions for reverting changes.
- `workspaces/<session-id>/`: default session directories.
- `sandboxes/`, `outputs/`, `frames/`: sandbox overlays, saved command
  output and screen frames, swept by the retention settings.

## Documentation

- [Runtime architecture](src/tinycua/docs/architecture.md): components, data
  flow, data model, events, restart recovery.
- [Roles](src/tinycua/docs/roles.md): each role's purpose, tools, sandbox and
  supervision.
- [HTTP API and CLI](src/tinycua-backend/README.md)
- [Web UI](src/tinycua-web/README.md)

## Subprojects

- `src/tinycua-sdk`: agent loop SDK (OpenAI-compatible providers, tools, run
  control)
- `src/tinycua`: runtime (main agent, workers, roles, tools, sandbox, store,
  CUA display)
- `src/tinycua-backend`: HTTP API (REST + SSE), web UI hosting and the
  `tinycua` CLI
- `src/tinycua-web`: React web UI
- `src/tinycua-finetune`: fine-tuning pipeline for tool-use models

## Development

The root `Makefile` runs each target in every subproject:

```bash
make install
make lint
make test
make clean
```
