# tinycua-backend

FastAPI server exposing the TinyCUA runtime over REST + SSE and serving the
web UI build, plus `tinycua`, a thin CLI client that talks only to the HTTP
API. The server is a thin layer over `tinycua.runtime.app.Runtime`; see
[../tinycua/docs/architecture.md](../tinycua/docs/architecture.md).

## Install

As command-line tools (`tinycua-server`, `tinycua` on `PATH`), from the
repository root:

```bash
uv tool install --editable ./src/tinycua-backend
```

The install is editable, so it follows the source checkout. The runtime
(`../tinycua`) and SDK (`../tinycua-sdk`) are resolved from their sibling
paths.

For development inside this subproject:

```bash
uv sync
uv run tinycua-server
uv run pytest
make lint
```

## Server

```bash
tinycua-server [--host 127.0.0.1] [--port 48765] [--data-dir DIR]
```

| Option | Default | Notes |
|---|---|---|
| `--host` | `127.0.0.1` | There is no authentication; keep it on loopback. |
| `--port` | `48765` | If the port is already taken, pick another, e.g. `--port 48777`, and pass the same URL to the CLI with `--url`. |
| `--data-dir` | `$TINYCUA_DATA_DIR`, else `~/.local/share/tinycua` | Database, blobs, sandboxes, outputs, frames, default workspaces. |

| Environment variable | Meaning |
|---|---|
| `TINYCUA_DATA_DIR` | Data directory when `--data-dir` is not given. |
| `TINYCUA_WEB_DIST` | Web build to serve; default `../tinycua-web/dist` relative to this subproject's source (works with the editable install). |

On startup the server opens the runtime: it migrates the database, marks
agents left running by a previous process as `interrupted` (held), denies
pending approvals and probes the bubblewrap sandbox. It sweeps sandboxes,
saved outputs and screen frames at startup and hourly (`retention_days`,
`retention_max_gb`, the size budget per directory) and deletes display logs
older than `retention_days`. On shutdown it stops every virtual display.

## API reference

Base URL `http://127.0.0.1:<port>`. JSON everywhere. The OpenAPI schema is
at `/openapi.json`.

### Errors

Every error has the body:

```json
{"error": {"code": "not_found", "message": "session not found"}}
```

| Code | Status | When |
|---|---|---|
| `not_found` | 404 | Unknown session, agent, profile, change, approval, question, frame, `/api` route, or no web build |
| `invalid_input` | 422 (or the framework's 4xx) | Body/query validation failure (message `<field>: <reason>`), bad workdir, unknown model profile, workdir change |
| `conflict` | 409 | Control of an ended agent, revert conflict, approval already decided |
| `no_model_profile` | 409 | Sending a message to a session without a usable model profile |
| `too_large` | 413 | Attachment over 10 MB |
| `workdir_unavailable` | 409 | Session workdir missing or unwritable, or `.tinycua/attachments` is a symlink or not a folder |
| `upstream_error` | 502 | `/models` of a profile's endpoint failed |
| `internal` | 500 | Unhandled error (details are only logged) |

### Settings

| Method and path | Body | Response |
|---|---|---|
| `GET /api/settings` | | Settings |
| `PUT /api/settings` | Any subset of Settings | Settings (applied live) |

Settings: `{"max_parallel_llm": 1, "searxng_url": null, "allow_private_fetch":
false, "retention_days": 7, "retention_max_gb": 2, "max_iterations": 0,
"max_fix_rounds": 3, "default_approval_mode": "ask"}`.
Validation: `max_parallel_llm` 1..16, `searxng_url` an http(s) URL or `null`,
`allow_private_fetch` a boolean, retention values > 0, `max_iterations` and
`max_fix_rounds` integers >= 0, `default_approval_mode` `"ask"` or `"yolo"`
(the global approval mode: saving it switches every existing session, and
sessions created without a mode use it). `max_parallel_llm`, `max_iterations` and
`max_fix_rounds` are applied live. `max_fix_rounds` caps how often a Result
Reviewer may send a task back with `request_fix` (`0` = no limit; a chain
already past the new cap is capped at its next review).
`max_iterations` caps the LLM turns of every agent run started afterwards
(`0`, the default, = no limit, though the `no_progress` safety stop still
applies; runs already going keep their cap); an agent that reaches
the cap ends `failed` with error `max_iterations`. The others are read when
an agent is built or the sweeper runs. The CLI sets any key with
`tinycua settings --set max_iterations=0`.

### Model profiles

Profile: `{"id", "name", "base_url", "model", "supports_vision", "max_context",
"created_at", "has_api_key"}`. The key itself is never returned.

| Method and path | Body | Response |
|---|---|---|
| `GET /api/model-profiles` | | `[Profile]`, oldest first |
| `POST /api/model-profiles` | `{"name", "base_url", "model", "api_key"?, "supports_vision"? (false), "max_context"? (131072)}` | `201` Profile |
| `PUT /api/model-profiles/{id}` | Same as POST; an empty or missing `api_key` keeps the stored key | Profile |
| `DELETE /api/model-profiles/{id}` | | `204`; sessions using it lose their profile |
| `GET /api/model-profiles/{id}/models` | | `{"models": ["<id>", ...]}` from `<base_url>/models` |

`base_url` is the OpenAI-compatible base including `/v1`, for example
`http://127.0.0.1:8080/v1`.

### Folders

| Method and path | Body | Response |
|---|---|---|
| `GET /api/server` | | `{"workspace_mount": {"server_path": "/workspace", "host_path"} \| null}`; set from `$TINYCUA_HOST_WORKSPACE` (absolute) and `$TINYCUA_SERVER_WORKSPACE` (where it is mounted, default `/workspace`), which compose passes |
| `GET /api/folders?path=<absolute path>` | | `{"path", "parent", "writable", "folders": [{"name", "path", "modified", "writable"}], "truncated"}` |
| `POST /api/folders` | `{"parent", "name"}` | `201` `{"name", "path", "modified", "writable"}` |

Lists the visible (not dot-prefixed) sub-folders of a folder on the server,
sorted by name, at most 500 (`truncated` is then `true`), for the web UI's
workdir picker. Without `path` it lists the server user's home folder. `path`
is resolved; `parent` is `null` at the root; `writable` says whether the folder
can be a session workdir. Each sub-folder also has `modified` (epoch seconds,
`null` when it cannot be read) and its own `writable`. Folder names only: files
are never listed. A
relative path or one with a NUL character is `422 invalid_input`, a missing
path or a non-folder `404 not_found`, an unreadable folder `403 forbidden`.

`POST /api/folders` makes one new folder `name` directly inside the existing
absolute folder `parent`, for the picker's "New folder"; it never creates
missing parents. `name` is trimmed and must be a single visible folder name: not
empty, not starting with a dot, without `/`, `\` or control characters, at most
255 bytes (`422 invalid_input` otherwise, as for a relative `parent` or one with
a NUL character). A missing `parent` or a non-folder is `404 not_found`, a name
already taken by a file or folder `409 conflict`, and a folder the server cannot
write to `403 forbidden`.

### Sessions

Session: `{"id", "title", "workdir", "model_profile_id", "approval_mode":
"ask" | "yolo", "created_at", "updated_at"}`.

| Method and path | Body | Response |
|---|---|---|
| `GET /api/sessions` | | `[Session]`, most recently updated first (sending a message updates `updated_at`) |
| `POST /api/sessions` | `{"title"?, "workdir"?, "model_profile_id"?, "approval_mode"? (the `default_approval_mode` setting)}` | `201` Session |
| `GET /api/sessions/{id}` | | Session |
| `PATCH /api/sessions/{id}` | `{"title"?, "model_profile_id"?, "approval_mode"?}` (`workdir` only if unchanged) | Session |
| `DELETE /api/sessions/{id}` | | `204`; cancels workers (whole trees) and live agents, stops the display, deletes the session's records (the workdir is kept) |

`workdir` must be an existing absolute directory; without it a fresh
directory is created under `<data>/workspaces/<id>`. Without
`model_profile_id` the first profile is used.

### Chat and control

| Method and path | Body | Response |
|---|---|---|
| `POST /api/sessions/{id}/messages` | `{"text"}` | `{"reply", "main_id"}` |
| `POST /api/sessions/{id}/messages?wait=true&timeout=1800` | `{"text"}` | `{"reply", "main_id", "agents": [AgentSummary], "status": "settled" \| "timeout"}` |
| `POST /api/sessions/{id}/rewind` | `{"seq": int, "text": str}` | `{"reply", "main_id", "restored": [path]}` |
| `POST /api/sessions/{id}/interrupt` | | `{"stopped": bool}` |
| `GET /api/sessions/{id}/agents` | | `[AgentSummary]` in creation order |
| `POST /api/agents/{id}/control` | `{"action": "pause" \| "resume" \| "cancel", "message"?}` | AgentSummary |
| `GET /api/agents/{id}/messages` | | `[message]`, each with its `seq` |

- `messages` runs one main turn: interrupt-pause the session's workers, run
  the main agent, auto-resume. The call returns when the main turn ends.
  While main waits on its own `ask_user` question, the message answers that
  question instead: `reply` is `null`, no new turn starts, and text that does
  not fit the answer limits is `422`.
  With `wait=true` it then waits until the conductor's watched workers and
  their report turns have finished (currently this covers every session in
  the process), and `reply` is the main agent's latest result.
- `rewind` resends or edits one of the user's messages. `seq` is the main
  agent's message seq. It stops the main turn and the workers main started
  since that message, restores the files they changed since (newest first),
  deletes the message, everything after it and those workers, publishes
  `session.rewound`, then runs `text` as a new main turn. Workers started
  before the message keep running. A `seq` that is not a user message, or a
  file edited outside TinyCUA since its last recorded change, is
  `409 rewind_refused` (the message names the files; nothing is deleted).
- `interrupt` cancels the live main turn only; workers are not touched.
- `control`: `pause` holds the agent (it stays paused across auto-resume),
  `resume` clears the hold and resumes a live run (steering it with
  `message` first), `cancel` cancels it. An ended agent returns `409`.
  `cancel` on a worker (Information Digester) cancels the worker and every subagent of
  it that has not ended, also after a restart, and publishes
  `worker.finished` with `status: "cancelled"`; if the worker was running,
  the main agent gets a report turn. On a worker left `interrupted` by a
  restart, `resume` continues it with `message` (default "Continue where
  you left off.") and the main agent reports when it ends. `resume` on an
  interrupted subagent returns `409 conflict` (resume its worker instead);
  on an interrupted main agent it only clears the hold.

AgentSummary: `{"id", "parent_id", "worker_id", "role", "status", "hold":
bool, "title", "result", "error", "created_at", "ended_at", "sandbox_dir", "task_id"}`.
`sandbox_dir` is where a sandboxed agent's writes go; `null` means the agent
writes the session workdir. `task_id` is the task whose `execute_task`
delegation chain the agent belongs to (`null` otherwise). Build the tree from `parent_id`.

### Trace, changes, approvals and questions

| Method and path | Body | Response |
|---|---|---|
| `GET /api/sessions/{id}/export?format=json\|jsonl` | | Download. `json`: `{"session", "agents": [agent with "messages" and "children"]}`. `jsonl`: one message per line with `agent_id`, `agent_role`, `parent_id`. |
| `GET /api/sessions/{id}/work` | | `[{"worker_id", "title", "status", "goal", "goal_version", "goal_summary", "tasks": [{"id", "parent_id", "title", "description", "status", "result"}], "facts": [{"id", "agent_run_id", "statement", "source", "created_at"}]}]`, one per worker in creation order; `goal`/`goal_version`/`goal_summary` are `null` before a goal is set; `goal_summary` is the 1–2 sentence summary (at most 200 characters) that task-focused agents see instead of the full goal |
| `GET /api/sessions/{id}/changes` | | `[{"id", "agent_run_id", "path", "diff", "created_at", "reverted_at"}]`, newest first |
| `POST /api/changes/{id}/revert` | | The change row; `409` if already reverted or the file changed since |
| `GET /api/sessions/{id}/approvals?status=pending\|approved\|denied` | | `[{"id", "agent_run_id", "tool_name", "args", "status", "created_at"}]`, oldest first |
| `POST /api/approvals/{id}/decide` | `{"approve": bool}` | The approval; `409` if already decided |
| `GET /api/sessions/{id}/questions` | | Pending `ask_user` calls: `[{"call_id", "agent_run_id", "questions": [{"question", "multi_select", "options": [{"label", "description"?}]}], "created_at"}]`, oldest first |
| `POST /api/questions/{call_id}/answer` | Exactly one of: `{"answers": [{"choices": [int], "notes": {"<option index>": str}, "text": str \| null}]}`, one per question (`notes` only on chosen options; `text` is the user's own answer, instead of an option when single-select); `{"reply": str}`, one chat reply to the whole call; `{"declined": true}` | `{"call_id", "status": "answered" \| "declined"}` plus the body sent; `404` if the call is not pending (unknown, answered or cancelled); `422` if the answers do not fit the questions |

### Screen

| Method and path | Response |
|---|---|
| `GET /api/sessions/{id}/screen.png` | Latest frame of the session, or of one agent with `?agent=<agent id>` (`404` until a capture exists) |
| `GET /api/frames/{frame_id}.png` | One stored frame |

### Attachments

Attachment: `{"path", "name", "size", "content_type", "is_image"}`, where
`path` is relative to the session workdir. Files are stored directly in
`<workdir>/.tinycua/attachments/` with a sanitised, timestamped name and are
never overwritten or cleaned up automatically. A message refers to them by
path; the agent opens them with its `read` tool. Add `.tinycua/` to the
workdir's `.gitignore` to keep them out of version control.

| Method and path | Request | Response |
|---|---|---|
| `PUT /api/sessions/{id}/attachments?name=<file name>` | Raw file bytes (1 byte to 10 MB); optional `Content-Type` | `201` Attachment. `422` for an empty body or a name with a separator, control character or only dots; `413 too_large`; `409 workdir_unavailable` |
| `DELETE /api/sessions/{id}/attachments?path=<path>` | `path` exactly as `PUT` returned it | `204`. `422` for any other path or a target that is not a regular file; `404` if already gone |

### Event stream (SSE)

`GET /api/sessions/{id}/events?since=<seq>` streams `text/event-stream`:

```text
: connected

id: 42
event: agent.status
data: {"seq": 42, "session_id": "...", "agent_run_id": "main-1a2b3c4d", "type": "agent.status", "payload": {"status": "running", "hold": false}, "created_at": 1765190000.0}

event: llm.delta
data: {"seq": null, ..., "type": "llm.delta", "payload": {"kind": "content", "delta": "Hel"}}

: keep-alive
```

- Persisted events carry `id: <seq>`; ephemeral `llm.delta` and
  `llm.tool_delta` events have no `id:` and are never replayed.
- Persisted events after `since` (default 0, i.e. all) are replayed first,
  then live events follow. A numeric `Last-Event-ID` header overrides
  `since`, so browsers resume where they stopped.
- A `: keep-alive` comment is sent after 15 s without events.
- Event types and payloads are listed in
  [architecture.md § Events](../tinycua/docs/architecture.md#events).

### Static web UI

`/` and every unknown non-`/api` path serve the web build with an SPA
fallback to `index.html`. Unknown `/api` paths are JSON `404`s.

## CLI reference

```bash
tinycua [--url http://127.0.0.1:48765] <command>
```

| Command | Does |
|---|---|
| `tinycua profiles add --name N --base-url U --model M [--api-key K] [--supports-vision] [--max-context N]` | Create a model profile (vision off and `max_context` 131072 unless given). |
| `tinycua profiles list` | List profiles. |
| `tinycua sessions create [--title T] [--workdir D] [--mode ask\|yolo] [--profile ID]` | Create a session on profile `ID` (default: the first profile). |
| `tinycua sessions list` | List sessions. |
| `tinycua send SESSION TEXT` | Run one main turn; print the reply. |
| `tinycua send SESSION TEXT --wait [--timeout S]` | Also wait for workers and report turns; print the latest reply, status and agent tree. |
| `tinycua send SESSION TEXT --stream` | Stream the main agent's text and every agent's tool calls until the main turn ends. |
| `tinycua agents SESSION` | List the session's agents. |
| `tinycua control AGENT pause\|resume\|cancel [--message M]` | Hold, resume or cancel an agent. `resume` continues a worker left `interrupted` by a restart; `cancel` on a worker cancels its whole tree. |
| `tinycua approve APPROVAL_ID [--deny]` | Approve (default) or deny a pending approval. |
| `tinycua export SESSION [--format json\|jsonl] [-o FILE]` | Download the trace. |
| `tinycua settings [--set key=value ...]` | Show settings, or update them (values are parsed as JSON when possible). |

JSON responses are printed indented. API errors print `error: <message>` and
exit 1; an unreachable server prints `error: cannot reach <url>`; usage
errors exit 2.
