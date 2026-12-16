# TinyCUA beta architecture

This document describes how the TinyCUA beta is built: the processes, the
backend, the database, the HTTP API and the web UI. It is the overview. Three
documents hold the full detail and stay the source of truth for it:

- [Runtime architecture](../../src/tinycua/docs/architecture.md): every runtime
  component, the sandbox, delegation chains, rewind and restart recovery.
- [Roles](../../src/tinycua/docs/roles.md): each agent role, its prompt and tools.
- [Backend README](../../src/tinycua-backend/README.md): every endpoint with its
  fields and validation, and the CLI.

## System overview

TinyCUA is one local server process plus a browser UI. There is no cloud
service and no authentication: the server listens on `127.0.0.1` only.

```mermaid
flowchart LR
    subgraph Browser
        UI["Web UI<br/>(React)"]
    end
    CLI["tinycua CLI"]
    subgraph Server["tinycua-server (one Python process)"]
        API["Backend<br/>FastAPI: REST + SSE"]
        RT["Runtime<br/>agents, roles, tools"]
        SDK["SDK<br/>agent loop"]
    end
    DB[("SQLite<br/>tinycua.db")]
    FS["Data directory<br/>blobs, sandboxes, frames"]
    WD["Session workdir"]
    LLM["OpenAI-compatible<br/>model server"]

    UI -- "HTTP /api, SSE" --> API
    CLI -- "HTTP /api" --> API
    API --> RT
    RT --> SDK
    SDK -- "chat completions" --> LLM
    RT --> DB
    RT --> FS
    RT -- "bubblewrap sandbox<br/>or real writes" --> WD
```

| Subproject | Language | Role |
|---|---|---|
| `src/tinycua-sdk` | Python | Agent loop library: one controllable conversation with a model (`AgentRun`), tool schemas, provider clients. |
| `src/tinycua` | Python | Runtime: store, event bus, roles, tools, sandbox, screen control. No HTTP. |
| `src/tinycua-backend` | Python | FastAPI server exposing the runtime over REST and SSE, the `tinycua-server` and `tinycua` commands, and the static web build. |
| `src/tinycua-web` | TypeScript | React single-page app. It talks only to the HTTP API. |

The backend imports the runtime as a library and runs it in the same process
and event loop. The web UI is built to static files (`src/tinycua-web/dist`)
that the backend serves, so one port serves both the UI and the API. The
default port is `48765`.

## Backend architecture

### Layers

```mermaid
flowchart TB
    subgraph backend["tinycua-backend"]
        routes["app.py<br/>routers: config, sessions, agents"]
        models["models.py<br/>request validation (Pydantic)"]
        attach["attachments.py"]
    end
    subgraph runtime["tinycua (runtime)"]
        conductor["Conductor<br/>main turns, rewind"]
        workers["Workers<br/>workers and delegation chains"]
        host["AgentHost<br/>one row and one run per agent"]
        bus["EventBus"]
        gate["LLMGate"]
        guards["Approvals, ChangeLog"]
        tools["Tools<br/>files, bash, web, process, screen"]
        store["Database (SQLite)"]
    end
    sdk["tinycua-sdk<br/>AgentRun"]

    routes --> models
    routes --> attach
    routes --> conductor
    routes --> host
    conductor --> workers
    conductor --> host
    workers --> host
    host --> sdk
    host --> bus
    host --> gate
    host --> guards
    host --> tools
    bus --> store
    host --> store
    guards --> store
```

- **Backend** (`tinycua_backend/app.py`): three routers (`config`,
  `sessions`, `agents`), request models, error mapping, the SSE endpoint and
  the static file fallback. It holds no agent logic. `create_app` opens one
  `Runtime` for the data directory at startup and closes it at shutdown.
- **Runtime** (`tinycua/runtime/app.py`): `Runtime.open(data_dir)` builds every
  component below and runs restart recovery. It is the only entry point a
  server or script needs.
- **SDK** (`tinycua_sdk/agent/run.py`): `AgentRun` runs one conversation as a
  background task and exposes pause, resume, steer and cancel. Hooks let the
  runtime persist each turn, publish events, queue for the model and guard
  tool calls.

### Main runtime components

| Component | Module | What it does |
|---|---|---|
| `Conductor` | `runtime/conductor.py` | Runs the main agent's turns, one at a time per session. Gives main its worker tools. Runs a report turn when a worker ends. Performs rewinds. |
| `Workers` | `runtime/worker.py` | Starts, continues and cancels workers, and runs their delegation chains. |
| `AgentHost` | `runtime/agents.py` | Owns every agent: one `agent_runs` row and, while it runs, one `AgentRun`. |
| `EventBus` | `runtime/events.py` | Stores an event, then sends it to subscribers. The SSE endpoint is a subscriber. |
| `LLMGate` | `runtime/gate.py` | Limits how many model calls run at once (`max_parallel_llm`). The main agent is served first. |
| `Approvals` | `runtime/approvals.py` | Holds a gated tool call until the user approves or denies it. |
| `ChangeLog` | `runtime/changes.py` | Records every real file change with before and after content and a diff, and can revert it. |
| `Compactor` | `runtime/compaction.py` | Shrinks a long history into a summary without a model call. |
| `WorkStore` | `runtime/work.py` | A worker's goal versions, tasks and facts. |
| Sandbox | `tools/shell.py`, `tools/workspace.py` | Runs sandboxed agents under bubblewrap with a copy-on-write view of the workdir. |
| Screen | `cua/` | One virtual X display (Xvfb) per agent, with capture and input tools. |

### Agents

Every model call sees only what one role needs. A session has one persistent
**main** agent. Main starts long-running **workers**; each worker is an
**Information Digester** that plans and delegates to short-lived subagents.

```mermaid
flowchart TB
    user(["User"]) --> main["main"]
    main -- "start_worker" --> digester["Information Digester<br/>(one per worker)"]
    digester --> finder["Fact Finder"]
    digester -- "plan chain" --> analyzer["Task Analyzer"]
    analyzer --> assessor["Task Assessor"]
    digester -- "task chain" --> executor["Task Executor"]
    executor --> reviewer["Result Reviewer"]
    digester -- "report" --> main
```

| Role | Sandboxed | Purpose |
|---|---|---|
| `main` | no (it has no file write tools) | Talks to the user, starts and controls workers. |
| `information_digester` | yes | Owns a worker's goal, facts and tasks; delegates. |
| `fact_finder` | yes | Looks something up and records facts. |
| `task_analyzer` | yes | Proposes a plan as structured tasks. |
| `task_assessor` | yes | Approves the plan or sends it back. |
| `task_executor` | no (real writes, recorded in the change log) | Does one task. |
| `result_reviewer` | yes | Approves the result, asks for a fix, or asks for a new plan. |

A sandboxed agent's writes go to its own overlay folder, never to the
workdir. Only the Task Executor changes real files, and in an `ask` session
each of its gated calls waits for the user's approval.

### One user message

```mermaid
sequenceDiagram
    participant UI as Web UI
    participant API as Backend
    participant C as Conductor
    participant M as main agent
    participant W as Worker
    participant DB as SQLite
    UI->>API: POST /api/sessions/{id}/messages
    API->>C: send(session, text)
    C->>W: pause running workers
    C->>M: start turn
    M->>DB: store messages and events
    DB-->>UI: SSE events (replayed, then live)
    M->>W: start_worker (ends main's turn)
    C->>W: resume workers
    API-->>UI: {reply, main_id}
    W->>DB: messages, events, tasks, facts, file changes
    DB-->>UI: SSE events
    W->>C: worker finished
    C->>M: report turn
```

The request returns when the main turn ends. Workers keep running; the UI
follows them through the event stream.

## Database

TinyCUA uses one **SQLite** file, `<data dir>/tinycua.db`, through
`aiosqlite`. There is no ORM: `tinycua/store/db.py` is a thin wrapper that
runs parameterised SQL and commits after each statement. The connection uses
WAL mode with foreign keys on.

The schema is a set of numbered SQL files in `tinycua/store/schema/`, applied
in order when the database opens:

| Migration | Adds |
|---|---|
| `001_core.sql` | Settings, model profiles, sessions, agents, messages with full-text search, events, compactions, pins, notes. |
| `002_work.sql` | File changes, approvals, worker goals, tasks, facts. |
| `003_role_names.sql` | Renames early role names to the current ones. |
| `004_agent_task.sql` | `agent_runs.task_id`. |
| `005_goal_summary.sql` | `worker_goals.summary`. |

### Entity relationship diagram

Solid lines are foreign keys enforced by SQLite. Dotted lines are references
kept by the code only: the column holds an id but the table has no constraint.

```mermaid
erDiagram
    model_profiles ||--o{ sessions : "model_profile_id (SET NULL)"
    sessions ||--o{ agent_runs : "session_id (CASCADE)"
    agent_runs ||--o{ agent_runs : "parent_id (CASCADE)"
    agent_runs ||--o{ messages : "agent_run_id (CASCADE)"
    agent_runs ||--o{ compactions : "agent_run_id (CASCADE)"
    agent_runs ||--o{ notes : "agent_run_id (CASCADE)"
    sessions ||--o{ events : "session_id (CASCADE)"
    sessions ||--o{ file_changes : "session_id (CASCADE)"
    sessions ||--o{ approvals : "session_id (CASCADE)"
    tasks ||--o{ tasks : "parent_id (CASCADE)"
    agent_runs ||..o{ events : "agent_run_id"
    agent_runs ||..o{ file_changes : "agent_run_id"
    agent_runs ||..o{ approvals : "agent_run_id"
    agent_runs ||..o{ worker_goals : "worker_id"
    agent_runs ||..o{ tasks : "worker_id"
    agent_runs ||..o{ facts : "worker_id"
    tasks ||..o{ agent_runs : "task_id"

    settings {
        TEXT key PK
        TEXT value_json
    }
    model_profiles {
        TEXT id PK
        TEXT name
        TEXT base_url
        TEXT api_key
        TEXT model
        INTEGER supports_vision
        INTEGER max_context
        REAL created_at
    }
    sessions {
        TEXT id PK
        TEXT title
        TEXT workdir
        TEXT model_profile_id FK
        TEXT approval_mode "ask or yolo"
        REAL created_at
        REAL updated_at
    }
    agent_runs {
        TEXT id PK "role-8hex"
        TEXT session_id FK
        TEXT parent_id FK
        TEXT worker_id
        TEXT role
        TEXT status
        INTEGER hold
        TEXT title
        TEXT brief
        TEXT sandbox_dir
        TEXT result
        TEXT error
        INTEGER task_id
        REAL created_at
        REAL updated_at
        REAL ended_at
    }
    messages {
        INTEGER id PK
        TEXT agent_run_id FK
        INTEGER seq "unique per agent"
        TEXT role
        TEXT content_json
        TEXT text
        REAL created_at
    }
    events {
        INTEGER seq PK
        TEXT session_id FK
        TEXT agent_run_id
        TEXT type
        TEXT payload_json
        REAL created_at
    }
    compactions {
        INTEGER id PK
        TEXT agent_run_id FK
        INTEGER upto_seq
        TEXT summary_json
        REAL created_at
    }
    pins {
        TEXT scope_id PK "agent or session id"
        TEXT key PK
        TEXT text
        TEXT source "agent or user"
        REAL created_at
    }
    notes {
        INTEGER id PK
        TEXT agent_run_id FK
        TEXT tag
        INTEGER from_seq
        INTEGER to_seq
        TEXT title
        TEXT body
        INTEGER open
        REAL created_at
    }
    file_changes {
        INTEGER id PK
        TEXT session_id FK
        TEXT agent_run_id
        TEXT path
        TEXT before_sha
        TEXT after_sha
        TEXT diff
        REAL created_at
        REAL reverted_at
    }
    approvals {
        TEXT id PK
        TEXT session_id FK
        TEXT agent_run_id
        TEXT tool_name
        TEXT args_json
        TEXT status "pending, approved, denied"
        REAL created_at
        REAL decided_at
    }
    worker_goals {
        TEXT worker_id PK
        INTEGER version PK
        TEXT content
        TEXT summary
        REAL created_at
    }
    tasks {
        INTEGER id PK
        TEXT worker_id
        INTEGER parent_id FK
        TEXT title
        TEXT description
        TEXT status
        TEXT result
        REAL created_at
        REAL updated_at
    }
    facts {
        INTEGER id PK
        TEXT worker_id
        TEXT agent_run_id
        TEXT statement
        TEXT source
        REAL created_at
    }
```

### Tables

| Table | Holds | Notes |
|---|---|---|
| `settings` | Global settings as JSON values | Keys: `max_parallel_llm`, `searxng_url`, `allow_private_fetch`, `retention_days`, `retention_max_gb`, `max_iterations`, `max_fix_rounds`, `default_approval_mode`. |
| `model_profiles` | OpenAI-compatible endpoints | The API key is stored here and never returned by the API. |
| `sessions` | One conversation with its workdir | `approval_mode` always equals the `default_approval_mode` setting. Deleting a session deletes everything below it; the workdir is kept. |
| `agent_runs` | Every agent, as a tree through `parent_id` | `worker_id` is the id of the Information Digester the agent belongs to. Status: `pending`, `running`, `paused`, `awaiting_approval`, `interrupted`, `done`, `failed`, `cancelled`. |
| `messages` | The full model-bound history of each agent | `seq` orders an agent's messages. |
| `messages_fts` | FTS5 index over `messages.text` | Kept in step by triggers; used by `recall` and transcript search. |
| `events` | Everything the UI streams | Append-only, except that a rewind deletes the events it undoes. |
| `compactions` | One summary per compaction | Raw messages are kept. |
| `pins` | Standing context shown in every summary | `scope_id` is an agent id or a session id. |
| `notes` | Labelled ranges written by the `mark` tool | |
| `file_changes` | Every real file change with its diff | File content lives in `<data dir>/blobs/` by hash. |
| `approvals` | Gated tool calls and their decisions | |
| `worker_goals` | Versions of a worker's goal | The highest version is current. |
| `tasks` | A worker's task tree | Status: `pending`, `in_progress`, `done`, `failed`, `skipped`. |
| `facts` | A worker's shared fact ledger | |

`worker_goals`, `tasks`, `facts` and `pins` have no foreign key to
`agent_runs` or `sessions`, so SQLite does not delete them with their owner.
A rewind deletes the goals, tasks and facts of the workers it removes.
Deleting a session does not: those rows stay in the database with no owner.

### Files beside the database

| Path under the data directory | Content |
|---|---|
| `tinycua.db` | The database. |
| `blobs/` | File versions for the change log, by content hash. |
| `workspaces/<session id>/` | Default workdir of a session created without one. |
| `sandboxes/<agent id>/` | Overlay folders of sandboxed agents. |
| `outputs/<agent id>/` | Full text of long command output. |
| `frames/<session id>/<agent id>/` | Screen captures as PNG. |
| `displays/<session id>.log` | Logs of the virtual display and launched apps. |

The data directory is `$TINYCUA_DATA_DIR`, else `~/.local/share/tinycua`.
`sandboxes`, `outputs` and `frames` are swept hourly by age
(`retention_days`) and size (`retention_max_gb`). Uploaded attachments are
stored in the session workdir, under `.tinycua/attachments/`.

## API contract

All endpoints are under `/api` and use JSON unless noted. There is no
authentication. Field-level detail and validation rules are in the
[backend README](../../src/tinycua-backend/README.md).

### Conventions

- **Errors** always have this body, with a matching HTTP status:

  ```json
  {"error": {"code": "not_found", "message": "session not found"}}
  ```

  | Code | Status | Meaning |
  |---|---|---|
  | `invalid_input` | 422 | A body, query or path value failed validation. |
  | `not_found` | 404 | Unknown resource or `/api` route. |
  | `forbidden` | 403 | The server may not read or write that folder. |
  | `conflict` | 409 | The resource is in a state that does not allow the action. |
  | `no_model_profile` | 409 | The session has no usable model profile. |
  | `rewind_refused` | 409 | The message is not the user's, or a file changed outside TinyCUA. |
  | `workdir_unavailable` | 409 | The session workdir is missing or not writable. |
  | `too_large` | 413 | An attachment is over 10 MB. |
  | `upstream_error` | 502 | The model server did not answer. |
  | `internal` | 500 | Unhandled error; details are only logged. |

- **Times** are Unix seconds as numbers.
- **Ids** are strings: sessions are 12 hex characters, agents are
  `<role>-<8 hex>`, approvals are `apr-...`.

### Settings, profiles and folders

| Method and path | Purpose |
|---|---|
| `GET /api/server` | Where the server runs: the Docker workspace mount, or `null`. |
| `GET /api/settings` | Read the global settings. |
| `PUT /api/settings` | Change any subset of the settings. |
| `GET /api/model-profiles` | List model profiles (without keys). |
| `POST /api/model-profiles` | Create a profile. |
| `PUT /api/model-profiles/{id}` | Update a profile; an empty key keeps the stored one. |
| `DELETE /api/model-profiles/{id}` | Delete a profile. |
| `GET /api/model-profiles/{id}/models` | List the models the profile's endpoint offers. |
| `GET /api/folders?path=` | List the sub-folders of a folder, for the workdir picker. |
| `POST /api/folders` | Create one folder inside an existing one. |

### Sessions

| Method and path | Purpose |
|---|---|
| `GET /api/sessions` | List sessions, most recently updated first. |
| `POST /api/sessions` | Create a session (`title`, `workdir`, `model_profile_id`, `approval_mode`, all optional). |
| `GET /api/sessions/{id}` | Read one session. |
| `PATCH /api/sessions/{id}` | Change the title, model profile or approval mode. |
| `DELETE /api/sessions/{id}` | Stop its agents and delete its records; the workdir is kept. |
| `PUT /api/sessions/{id}/attachments?name=` | Upload a file (raw body, up to 10 MB) into the workdir. |
| `DELETE /api/sessions/{id}/attachments?path=` | Delete an uploaded file. |

### Chat and agent control

| Method and path | Purpose |
|---|---|
| `POST /api/sessions/{id}/messages` | Send a message and run one main turn. `?wait=true` also waits for the workers. |
| `POST /api/sessions/{id}/rewind` | Go back to before one of the user's messages (`seq`) and send `text` instead. |
| `POST /api/sessions/{id}/interrupt` | Stop the running main turn. |
| `GET /api/sessions/{id}/agents` | List the session's agents. |
| `POST /api/agents/{id}/control` | `pause`, `resume` or `cancel` one agent. |
| `GET /api/agents/{id}/messages` | Read one agent's stored messages. |

### Work, changes, approvals and screen

| Method and path | Purpose |
|---|---|
| `GET /api/sessions/{id}/work` | Each worker's goal, tasks and facts. |
| `GET /api/sessions/{id}/changes` | File changes with diffs, newest first. |
| `POST /api/changes/{id}/revert` | Undo one file change. |
| `GET /api/sessions/{id}/approvals?status=` | List approvals. |
| `POST /api/approvals/{id}/decide` | Approve or deny one gated tool call. |
| `GET /api/sessions/{id}/export?format=json\|jsonl` | Download the session's transcripts. |
| `GET /api/sessions/{id}/screen.png` | Latest screen capture (`?agent=` for one agent). |
| `GET /api/frames/{frame_id}.png` | One stored screen capture. |

### Event stream

`GET /api/sessions/{id}/events?since=<seq>` is a Server-Sent Events stream.
Stored events after `since` are replayed first, then live events follow. A
`Last-Event-ID` header overrides `since`, so a browser that reconnects
resumes where it stopped.

Every event has the same shape:

```json
{"seq": 42, "session_id": "...", "agent_run_id": "main-1a2b3c4d",
 "type": "agent.status", "payload": {"status": "running", "hold": false},
 "created_at": 1765190000.0}
```

| Type | Payload | Stored |
|---|---|---|
| `agent.created` | The agent row | yes |
| `agent.status` | `{status, hold}` | yes |
| `llm.delta` | `{kind: "content" \| "reasoning", delta}` | no |
| `llm.tool_delta` | `{index, id, name, delta}` | no |
| `llm.usage` | `{input_tokens, output_tokens, total_tokens}` | yes |
| `tool.started` | `{call: {id, name, arguments}}` | yes |
| `tool.finished` | `{call, result}` | yes |
| `run.steered` | `{content}` | yes |
| `approval.requested` | `{id, tool, arguments}` | yes |
| `approval.decided` | `{id, status}` | yes |
| `worker.finished` | `{worker_id, status, summary}` | yes |
| `screen.frame` | `{frame_id, width, height}` | yes |
| `session.rewound` | `{seq}` | yes |

Events that are not stored have `seq: null`, carry no SSE `id:` and are never
replayed.

### Static files

Every path outside `/api` serves the web build, falling back to `index.html`
so the single-page app can handle its own routes.

## Frontend architecture

The web UI is a single-page app: React 19, TypeScript, Vite and Tailwind CSS,
tested with Vitest and linted with oxlint. It has no state library and no
router library.

### Structure

| Folder (`src/tinycua-web/src`) | Content |
|---|---|
| `api/` | `client.ts` (typed `fetch` wrapper, one function per endpoint), `types.ts` (API shapes), `useEventStream.ts` (SSE subscription). |
| `state/` | Pure reducers and selectors: `session.ts` (the live session store), `chat.ts` (messages to chat items), `trace.ts`, `changes.ts`, `work.ts`, `panelTabs.ts`, `prefs.ts` and others. No React in the logic, so it is unit-tested directly. |
| `components/` | Views: `chat/` (conversation, composer, approval cards), `panels/` (Agents, Tasks, Trace, Changes, Screen), `panel/` (the tabbed side panel), `rail/` (session list), `dialogs/`, `settings/`. |
| `pages/` | `FirstRun.tsx` and `SettingsPage.tsx`. |
| `hooks/` | Keyboard shortcuts, notifications, session rail status, work polling. |
| `App.tsx` | The shell: routing, session list, top bar, layout. |

### Data flow

```mermaid
flowchart LR
    REST["REST snapshots<br/>agents, approvals, messages"] --> reducer
    SSE["SSE events"] --> reducer["sessionReducer<br/>(state/session.ts)"]
    reducer --> state["SessionState"]
    state --> views["Chat and panels"]
    views -- "user actions" --> client["api/client.ts"]
    client --> REST
    views -- "optimistic updates" --> reducer
```

- **One store per open session.** `useSessionState` creates a `useReducer`
  store, loads the agents and pending approvals over REST, and feeds every
  SSE event into `sessionReducer`.
- **Stored history plus a live tail.** An agent's messages are fetched over
  REST when it settles. While it runs, streamed text and tool calls are kept
  in a live buffer and drawn after the stored messages.
- **Optimistic sends.** A sent message is shown at once and dropped when the
  stored history contains it.
- **Reconnects.** The browser's `EventSource` reconnects by itself and sends
  `Last-Event-ID`, so the server replays what was missed.
- **Routing** uses the URL hash: `#/s/<session id>` opens a session and
  `#/settings/<section>` opens Settings.
- **Preferences** (theme, editor, panel layout, drafts) are kept in the
  browser's `localStorage`; nothing about them is stored on the server.

### Build and serving

`npm run build` type-checks and writes `dist/`. `tinycua-server` serves that
folder (or `$TINYCUA_WEB_DIST`). In development, `npm run dev` runs Vite on
port 5173 and proxies `/api` to the backend.

## Deployment

| Way | Where | How |
|---|---|---|
| Native | Linux | `install.sh` builds the web UI and installs `tinycua-server` and `tinycua` with `uv tool install`. Needs bubblewrap and Xvfb. |
| Docker | macOS, Windows, development | `install.sh` (macOS), `install.ps1` (Windows) or `docker compose up`. The image contains bubblewrap and Xvfb; settings come from `.env`. |

See the [root README](../../README.md) for the commands.
