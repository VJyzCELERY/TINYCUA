# TINYCUA

TinyCUA is a local, web-based agent harness built for small language models.
It decomposes *context exposure*: a persistent **main agent** talks to you and
controls long-running **workers**; inside each worker an **Information Digester** plans and
judges while focused subagents (Fact Finders, Task Analyzer, Task Assessor,
Task Executor, Result Reviewer) each see only the goal and their own brief.

> Status: beta. Loopback only, no authentication.

## Web UI

![TinyCUA web UI: the session list on the left, the chat with the main agent in the middle, and a worker's goal, tasks and facts on the right](docs/ui/chat_session.png)

Chat with the main agent while a worker runs. The side panel shows the
worker's goal, tasks and facts, and can also show its agents, their traces,
file changes and screens. The session in the picture is an example.

See the [web UI guide](docs/ui/README.md) for pictures of every main view.

## Quick start

One command installs TinyCUA. Run it again to update; your data and settings
are kept.

**Linux** (installs on your computer):

```bash
curl -fsSL https://raw.githubusercontent.com/VJyzCELERY/TINYCUA/main/install.sh | sh
tinycua-server
```

It needs [uv](https://docs.astral.sh/uv/) and Node.js with npm, and it asks
before installing `bubblewrap` and `xvfb` with `sudo apt-get` if they are
missing. The source goes to `~/.local/share/tinycua/app`, and
`tinycua-server` and `tinycua` are put on your `PATH`.

**macOS** (runs in Docker, because TinyCUA needs Linux):

```bash
curl -fsSL https://raw.githubusercontent.com/VJyzCELERY/TINYCUA/main/install.sh | sh
```

**Windows** (PowerShell; runs in Docker):

```powershell
irm https://raw.githubusercontent.com/VJyzCELERY/TINYCUA/main/install.ps1 | iex
```

On macOS and Windows you need [Docker Desktop](https://docs.docker.com/get-docker/)
running. TinyCUA is downloaded to `~/tinycua`, built and started; the first
build takes several minutes. See [Run in Docker](#run-in-docker) for its
settings.

Then open http://127.0.0.1:48765, add a model profile in Settings and start a
session (in Docker, with a workdir under the workspace folder the installer
prints).

Set `TINYCUA_HOME` to install into another folder, and `TINYCUA_REF` to
install a branch, tag or commit other than `main`.

## Run in Docker

Docker is for development and for macOS and Windows; on Linux the
[Quick start](#quick-start) installs TinyCUA directly. The image runs the
server and web UI on Debian 13 with Xvfb and bubblewrap. On macOS and Windows
the installers do the steps below for you. To do them by hand from a checkout
of the repository:

```bash
cp .env.example .env
mkdir -p .tinycua/TINYCUA_DATA workspace
docker compose up --build -d
```

Then open http://127.0.0.1:48765. Compose reads its settings from `.env`:

| Setting | Default | Meaning |
|---|---|---|
| `TINYCUA_PORT` | `48765` | Host port, published on loopback only. |
| `TINYCUA_DATA` | `./.tinycua/TINYCUA_DATA` | Where the database, sandboxes and Chromium are kept: a folder, or `tinycua-data` for a Docker volume. |
| `TINYCUA_WORKSPACE` | `./workspace` | Folder on your computer that sessions can use. It is mounted under its own path, so use that same path as a session's workdir. Give an absolute path, for example your home folder. |
| `TINYCUA_WORKSPACE_TARGET` | same as `TINYCUA_WORKSPACE` | Windows only: the path of the workspace inside the container (`/workspace`), because a Windows path cannot be used there. |

- A `TINYCUA_DATA` folder must be on a Linux filesystem and writable by user
  id 1000, so create it yourself before the first start (Docker would create
  it as root). On macOS and Windows, or as another user, set
  `TINYCUA_DATA=tinycua-data`; the installers do this.
- Only files under the workspace folder exist on your computer. The web UI's ↗
  editor links open them; files elsewhere in the container (for example
  `/home/tinycua/...`) have no link and are lost when the container is
  recreated. On Windows the workspace is `/workspace` in the container; its
  files are shared but the editor links are not available.
- A model server on the host is reachable as
  `http://host.docker.internal:<llm-port>/v1` in the model profile.
- The container runs with `seccomp=unconfined` and `apparmor=unconfined`
  because bubblewrap needs to create user and mount namespaces, which
  Docker's default profiles block.
- CLI: `docker compose exec tinycua tinycua sessions list`.

## Prerequisites on Linux

| Requirement | Used for |
|---|---|
| Linux, Python 3.12+ and [uv](https://docs.astral.sh/uv/) | Runtime, server, CLI |
| Node.js and npm | Building the web UI |
| bubblewrap (`bwrap`) with unprivileged user namespaces and overlay support | Sandbox for every worker role; without it no worker can start |
| Xvfb | Per-session virtual display for the screen (CUA) tools |
| An OpenAI-compatible chat completions endpoint | The model, e.g. a local llama.cpp `llama-server` |

On Debian/Ubuntu: `sudo apt install bubblewrap xvfb`.

On macOS or Windows (or anywhere without these), use the Docker [Quick start](#quick-start) instead.

## Run from source

The Linux [Quick start](#quick-start) does steps 1 and 2 for you. To do them by
hand from a checkout of the repository:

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
tinycua-server                  # http://127.0.0.1:48765
tinycua-server --port 48777      # if 48765 is already taken
```

When you change the port, pass the same URL to the CLI, e.g.
`tinycua --url http://127.0.0.1:48777 ...`.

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

- [Release notes](RELEASE.md): what changed since the prototype.
- [Beta architecture](docs/beta/architecture.md): system overview, database
  schema and ERD, API contract and web UI architecture.
- [Runtime architecture](src/tinycua/docs/architecture.md): components, data
  flow, data model, events, restart recovery.
- [Roles](src/tinycua/docs/roles.md): each role's purpose, tools, sandbox and
  supervision.
- [HTTP API and CLI](src/tinycua-backend/README.md)
- [Web UI guide](docs/ui/README.md): what each view looks like and is for.
- [Web UI development](src/tinycua-web/README.md)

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
