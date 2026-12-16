# Design Document: Backend API Additions for the Web UI Redesign

**Spec**: `./spec.md`
**Status**: Draft
**Last Updated**: 2026-12-11

## Overview

All additions are implemented entirely in `src/tinycua-backend`. The first three are read-only queries over data the runtime already stores. No file in `src/tinycua` (the agent runtime) or `src/tinycua-sdk` changes: agents, roles, tools, prompts, compaction, the event bus, the stores and the schema stay exactly as they are. Goal history is read from the `worker_goals` table, which already keeps every version. The frame list is built from persisted `screen.frame` events, checked against the PNG files through the existing `FrameStore.path`, and joined to the agent's stored `tool_result` message that carries the frame id. Context size is the `input_tokens` of each agent's latest persisted `llm.usage` event; when the provider reports none, it is estimated with the runtime compactor's own `estimate_tokens` over the agent's stored compacted view and flagged as an estimate. The window comes from the live run's model or, for agents that are not live, from the session's profile. A new backend module holds these reads, so the route handlers in `app.py` stay thin. The backend already queries the runtime database directly for profiles, approvals and agent messages, so this follows an existing pattern rather than adding a new kind of coupling. The fourth, attachment upload, writes the request body as a new file under the session workdir's `.tinycua/attachments/` folder. The main agent already reads workdir files, including images, with its `read` tool, so the message only needs to carry the path and no agent code changes. The fifth, projects and session flags, lives in a backend-owned SQLite file (`<data>/backend.sqlite3`), separate from the runtime database. New sessions and forks are created only through the runtime's existing `rt.sessions.create`, and a fork copies no runtime rows: it stores the main agent's conversation as context text that the UI sends with the fork's first message. The sixth, the profile connection test, follows the existing `/models` proxy: it reads the saved profile, sends two short streamed chat-completion requests to its endpoint with `httpx`, and returns the outcome without storing anything.

## Architecture

### Components and Interactions

```text
Web UI ──HTTP──▶ tinycua_backend/app.py (routes, validation, error mapping)
                   │
                   ▼
                 tinycua_backend/reads.py (new; read-only)
                   │  goal_versions(db, worker_id) ─────────────▶ SELECT worker_goals
                   │  list_frames(rt, session_id, agent_id?) ───▶ SELECT events (screen.frame)
                   │                                              ├─ rt.frames.path(frame_id)   (existing, read-only)
                   │                                              └─ SELECT messages (tool_result)
                   │  context_sizes(db, session_id) ────────────▶ SELECT events (llm.usage)
                   │  max_contexts(rt, session_id, agent_ids) ──▶ rt.host.live(id)              (existing, read-only)
                   │                                              └─ SELECT model_profiles.max_context
                   │
                 tinycua_backend/attachments.py (new; writes only into the workdir)
                   │  store_attachment(workdir, name, body) ───▶ <workdir>/.tinycua/attachments/<stamp>-<safe name>
                   │
                 tinycua_backend/profile_test.py (new; outbound only, stores nothing)
                   │  run_test(profile, transport) ──────────────▶ POST <base_url>/chat/completions  (stream, twice)
                   │
                 tinycua_backend/projects.py (new; own store <data>/backend.sqlite3)
                   │  projects, session_flags, fork_context tables
                   │  assign_unassigned(rt) ─────────────────────▶ rt.sessions.list()          (existing, read-only)
                   │  create_session(rt, project, …) ────────────▶ rt.sessions.create(...)     (existing, as POST /api/sessions)
                   │  unread / live / needs-you ─────────────────▶ SELECT events, agent_runs, approvals
                   │  fork(rt, session_id) ──────────────────────▶ SELECT messages of the main agent; rt.sessions.create(...)
                   ▼
                 Runtime (src/tinycua) ── unchanged; only rt.sessions.create writes, exactly as today
```

- **Goal history**: `reads.goal_versions(db, worker_id)` selects `version, content, summary, created_at` from `worker_goals` ordered by `version`. It maps an empty `summary` through the runtime's existing pure function `tinycua.runtime.work.first_sentence`, so the fallback matches today's `current_goal_summary` exactly. `_worker_work` in `app.py` adds the list and still reads the three existing fields through `WorkStore` as today, so their behaviour cannot drift. A test checks that they equal the last list element.
- **Frame list**: `reads.list_frames(rt, session_id, agent_id=None)` selects `seq, agent_run_id, payload_json, created_at` from `events` where `type = 'screen.frame'` for the session (and agent), ordered by `seq`. For each frame:
  - `available` is `rt.frames.path(frame_id) is not None`, the same lookup `GET /api/frames/{id}.png` uses, so FR-008 holds by construction;
  - `message_seq` is resolved with one query per agent: `MIN(seq)` of `messages` with that `agent_run_id`, `role = 'tool_result'` and `text LIKE '%' || frame_id || '%'`.
- **Context size**: `reads.context_sizes(db, session_id)` returns `{agent_run_id: input_tokens}` from the latest `llm.usage` event per agent, in one grouped query (`MAX(seq)` per `agent_run_id`, joined back for the payload).
- **Context estimate**: for each agent whose entry is absent or not an integer, `reads.estimate_context(rt, agent_run_id)`:
  - reads the latest `compactions` row (`upto_seq`, `summary_json`) for the agent, read-only;
  - loads the stored transcript with the existing `rt.agents.messages(agent_run_id)` (decoded with the runtime's own `load_message`), and keeps the messages after `upto_seq`;
  - returns `estimate_tokens([summary?, *kept])`, importing `estimate_tokens` from `tinycua.runtime.compaction` so the number matches what the compactor uses, or `None` when there are no messages.
  The route sets `context_tokens_estimated` to `true` exactly when this path produced the value. The system prompt is not in the stored transcript, so the estimate leaves it out; this is accepted and documented, since rebuilding the prompt would mean running agent code.
- **Context window**: `reads.max_contexts(rt, session_id, agent_ids)` uses `rt.host.live(id).agent.config.llm_model.max_context` for live agents. For the rest it uses one `SELECT p.max_context FROM sessions s JOIN model_profiles p ...` (`null` without a profile). This query selects only `max_context`, so the profile's API key is never loaded; `Sessions.profile_for` is deliberately not used because it returns the key.
- **Attachments**: `PUT /api/sessions/{id}/attachments?name=` reads the session row for `workdir`, then streams `request.stream()` into `attachments.store_attachment`. That function:
  - validates `name` (base name only; rejects empty, `.`/`..`, NUL and control characters, then keeps `[A-Za-z0-9._-]`, maps other characters to `_`, and truncates to 100 characters with the extension kept);
  - resolves `<workdir>/.tinycua/attachments`, creates it with `mkdir(parents=True, exist_ok=True)`, and refuses if any part is a symlink or the resolved path is not inside the resolved workdir;
  - writes to `<stamp>-<safe name>` opened with `O_CREAT | O_EXCL | O_NOFOLLOW` (retrying with `-1`, `-2` … on a clash), counting bytes and, past 10 MB, closing and unlinking the partial file before raising;
  - returns the workdir-relative POSIX path, size, the request `Content-Type` (or one guessed from the extension), and `is_image` from the extension.
- **Attachment delete**: `DELETE /api/sessions/{id}/attachments?path=` calls `attachments.delete_attachment(workdir, path)`, which:
  - requires `path` to match `^\.tinycua/attachments/[A-Za-z0-9._-]{1,120}$` and not be `.` or `..` after the prefix;
  - resolves the attachments folder with the same symlink and containment checks as the upload;
  - `lstat`s the target inside that folder and refuses unless it is a regular file (`S_ISREG`), so a symlink or folder planted there is never followed or removed;
  - unlinks it with `os.unlink` and maps `FileNotFoundError` to `404`.
- **Projects store**: `projects.py` opens `<data>/backend.sqlite3` with the standard library `sqlite3` (calls run through `asyncio.to_thread`; WAL mode; foreign keys on). Tables:
  - `projects(id, name, workdir NULL, default_profile_id NULL, default_approval_mode, is_scratch, created_at, updated_at)`;
  - `session_flags(session_id PK, project_id FK, pinned, archived, unread, last_viewed_seq, forked_from NULL)`;
  - `fork_context(session_id PK, text, trimmed)`.
  
  A `schema_version` row allows later backend migrations. `default_profile_id` is checked against the runtime's profiles on write and read as `null` if that profile was later deleted.
- **Assignment** (FR-023): `assign_unassigned(rt)` runs at startup and at the start of every project or session listing. It compares `rt.sessions.list()` with `session_flags` and inserts the missing rows in one transaction, choosing the oldest project with the same workdir, then a new project named after the folder, then Scratch for workdirs under `rt.data_dir`.
- **Counts and unread**: one grouped query per listing over `agent_runs` (live via `rt.host.live`), pending `approvals`, and `events` with `seq > last_viewed_seq` and type in `approval.requested`, `worker.finished`, or `agent.status` from the agent whose role is `main`.
- **Fork** (FR-027): reads the main agent's `messages` with roles `user` and `assistant`, formats them as `User:` / `Assistant:` blocks under a header naming the original session, and drops whole turns from the oldest until `len(text) / 4` fits a quarter of the target profile's `max_context` (8,000 tokens without a profile). It then creates the session with `rt.sessions.create` and writes the flags and context.
- **Session delete**: the existing handler calls `projects.forget_session(id)` after the runtime delete succeeds.
- **Profile connection test** (FR-030 to FR-033): the route loads `base_url`, `model` and `api_key` with the same query `/models` uses and calls `profile_test.run_test(profile, transport)`, passing the app's existing `upstream_transport` hook so tests can script the upstream. `run_test`:
  - **chat**: `POST <base_url>/chat/completions` with `{"model", "stream": true, "max_tokens": 16, "temperature": 0, "messages": [{"role": "user", "content": "Reply with the word ok."}]}`; reads SSE `data:` lines until `[DONE]`, passing when any `delta.content` text arrives;
  - **tool_call**: run only if chat passed; the same request with `max_tokens: 64`, the message "Call report_status with status set to ok.", and one tool `report_status(status: string)`, no `tool_choice`; it joins `delta.tool_calls` fragments by `index` and passes when a call named `report_status` has arguments that `json.loads` to an object;
  - one `httpx.AsyncClient` with `timeout=httpx.Timeout(60)` per check, timed with `time.monotonic()`;
  - maps `ConnectError` to `unreachable`, `TimeoutException` to `timeout`, status 401/403 to `auth_failed`, 404 to `model_not_found`, other statuses to `upstream_status` ("endpoint returned HTTP <n>"), undecodable or choiceless streams to `bad_response`, and the two tool failures to `no_tool_call` and `bad_tool_arguments`. Messages are fixed backend strings; the upstream body and headers are never copied, and the key only travels in the `Authorization` header as `/models` sends it;
  - takes no slot of the runtime's LLM gate and writes nothing.
- **AgentSummary**: `_agent_summary(row, extras)` gains an optional mapping of the two new fields. The three call sites (`/agents`, `/control`, `/messages?wait=true`) compute `context_sizes` and `max_contexts` once per request and pass them in.

### Affected Components

| Component | Change Type | Notes |
|---|---|---|
| `src/tinycua-backend/tinycua_backend/reads.py` | New | `goal_versions`, `list_frames`, `context_sizes`, `max_contexts`; SQL reads and read-only runtime calls only |
| `src/tinycua-backend/tinycua_backend/profile_test.py` | New | `run_test(profile, transport)`: the two streamed checks, stream parsing, error-code mapping (FR-030 to FR-033) |
| `src/tinycua-backend/tinycua_backend/projects.py` | New | Backend-owned store, assignment, counts, unread, fork context |
| `src/tinycua-backend/tinycua_backend/attachments.py` | New | `store_attachment(workdir, name, chunks)`: name sanitising, containment and symlink checks, exclusive create, 10 MB limit. `delete_attachment(workdir, path)`: strict path pattern, regular-file check, unlink |
| `src/tinycua-backend/tinycua_backend/app.py` | Modified | `goal_versions` on `/work`; new `GET /api/sessions/{id}/frames`; `context_tokens`/`context_tokens_estimated`/`max_context` on every AgentSummary; new `PUT` and `DELETE /api/sessions/{id}/attachments`; new `POST /api/model-profiles/{id}/test`; `/api/projects` routes; `/flags`, `/viewed`, `/fork`, `/fork-context` session routes; session delete also clears flags |
| `src/tinycua-backend/tinycua_backend/models.py` | Modified | Pydantic query model for `agent` (pattern `[A-Za-z0-9_-]+`, the same rule `FrameStore` applies) and response models so the shapes appear in `/openapi.json` |
| `src/tinycua-backend/tests/` | New tests | Unit tests for `reads.py` and route tests, seeded through existing public runtime calls |
| `src/tinycua-backend/README.md` | Modified | API reference: `/work` shape, new Screen row, AgentSummary fields, the profile test route and its error codes, Attachments row and the `.tinycua/attachments/` folder (with the line a user may add to `.gitignore`) |
| `src/tinycua` (runtime) | Unchanged | Only read: `rt.db`, `rt.frames.path`, `rt.host.live`, `rt.host.list`/`get`, `rt.agents.messages`, and the pure `first_sentence` and `estimate_tokens` functions. The only write is the existing `rt.sessions.create` call |
| `src/tinycua-sdk` | Unchanged | — |
| `src/tinycua-web` | Unchanged here | Switches from its client-side fallbacks when the fields appear (redesign design, Phase 3) |

## Data Model

| Entity or Schema | Change | Migration / Compatibility |
|---|---|---|
| `worker_goals` | None; the backend reads all rows instead of the latest | No migration. Legacy rows with `summary = ''` use the first-sentence fallback |
| `events` (`screen.frame`, `llm.usage`) | None; new read queries filtered by `session_id`, `type`, `agent_run_id` | No migration. Queries use the existing `events_session(session_id, seq)` index. See Risks for large sessions |
| `messages` | None; `LIKE` lookup of a frame id in the `text` of `tool_result` rows | No migration |
| `model_profiles` | None; reads `max_context` only | The API key column is never selected |
| Frame PNG files | None | Retention may delete files while events remain; exposed as `available: false` |
| `/work` worker entry | Adds `goal_versions: [{version: int, goal: str, goal_summary: str, created_at: float}]` | Additive field |
| AgentSummary | Adds `context_tokens: int \| null`, `context_tokens_estimated: bool`, `max_context: int \| null` | Additive fields. The `agent.created` SSE payload (the raw row) is unchanged |
| `<data>/backend.sqlite3` (new, backend-owned) | `projects`, `session_flags`, `fork_context`, `schema_version` | Created on first start; existing sessions assigned by FR-023. Deleting the file loses only projects and flags; sessions are reassigned on the next start |
| Project (response) | `{id, name, workdir: str \| null, default_profile_id, default_approval_mode, session_count, archived_count, live_count, needs_you_count, workdir_exists, created_at, updated_at}` | New routes only |
| Session with flags (response) | Existing session row plus `{project_id, pinned, archived, unread, forked_from}` | New routes only; `GET /api/sessions` is unchanged |
| Attachment files (new) | Files under `<workdir>/.tinycua/attachments/`; nothing in the database | Created on demand; deleted only on an explicit `DELETE /attachments` for that one file (no automatic clean-up). Not shown in the Changes view, because only agent tools record changes |
| Attachment (response) | `{path: str, name: str, size: int, content_type: str, is_image: bool}` | New route only |
| Connection test result (response only) | `{chat: Check, tool_call: Check}`, Check = `{ok: bool \| null, latency_ms: int \| null, error: {code, message} \| null}` | New route only; nothing stored |
| Frame entry (new) | `{frame_id: str, agent_run_id: str, width: int \| null, height: int \| null, created_at: float, event_seq: int, message_seq: int \| null, available: bool}` | New route only |

## API / Interface Contracts

| Interface | Input | Output | Failure Behavior |
|---|---|---|---|
| `GET /api/sessions/{id}/work` | Session id | As today, plus `goal_versions` per worker, ascending by `version`; `[]` before the first goal | Unknown session: `404 not_found` (unchanged) |
| `GET /api/sessions/{id}/frames` | Session id; optional `agent` matching `[A-Za-z0-9_-]+` | `[Frame entry]`, oldest first (by `event_seq`); `[]` when none | Unknown session: `404 not_found` "session not found". Unknown agent or agent of another session: `404 not_found` "agent not found". Empty or malformed `agent`: `422 invalid_input` `agent: <reason>` |
| `PUT /api/sessions/{id}/attachments` | Session id; `name` query (1–255 characters); raw body; optional `Content-Type` | `201` Attachment | Unknown session: `404 not_found`. Bad or empty `name`, or empty body: `422 invalid_input`. Over 10 MB: `413 too_large` (partial file removed). Workdir missing or unwritable, or attachments path a symlink or not a directory: `409 workdir_unavailable`. Disk error: `500` with a generic message, no path in the body |
| `DELETE /api/sessions/{id}/attachments` | Session id; `path` query, exactly `.tinycua/attachments/<name>` as returned by `PUT` | `204` | Unknown session or missing file: `404 not_found`. Path not of that form, or target not a regular file (symlink, folder): `422 invalid_input`, nothing removed. Workdir missing or attachments folder a symlink: `409 workdir_unavailable`. Disk error: `500` generic |
| `POST /api/model-profiles/{id}/test` | Profile id; no body | `200 {chat, tool_call}` | Unknown profile: `404 not_found`. Upstream failures are results, not HTTP errors: `chat.ok: false` with `unreachable`, `timeout`, `auth_failed`, `model_not_found`, `upstream_status` or `bad_response`, and `tool_call` not run; `tool_call.ok: false` with those codes or `no_tool_call` / `bad_tool_arguments`. Unexpected backend error: `500` generic, no key or upstream text |
| `GET /api/projects` | — | `[Project]`, Scratch last | — |
| `POST /api/projects` | `{name (1–120), workdir, default_profile_id?, default_approval_mode}` | `201` Project | Bad workdir or unknown profile: `422 invalid_input` with the reason |
| `PATCH /api/projects/{id}` | Any of `name`, `default_profile_id`, `default_approval_mode`, `workdir` | Project | Unknown: `404`. `workdir` change with sessions, or on Scratch: `422` |
| `DELETE /api/projects/{id}` | — | `204` | Unknown: `404`. Has sessions: `409 project_not_empty` "N sessions"; Scratch: `409` |
| `POST /api/projects/{id}/sessions` | `{title?, model_profile_id?, approval_mode?}` | `201` Session with flags | Unknown project: `404`. Folder missing: `409 workdir_unavailable`. Runtime `SessionError`: `422` as today |
| `GET /api/projects/{id}/sessions` | `archived` (bool, default false) | `[Session with flags]` | Unknown project: `404` |
| `PATCH /api/sessions/{id}/flags` | Any of `pinned`, `archived`, `unread` (bool), `project_id` | Session with flags | Unknown session or project: `404`. Live agents on archive: `409 session_live`. Project with another workdir: `422` |
| `POST /api/sessions/{id}/viewed` | — | Session with flags | Unknown: `404` |
| `POST /api/sessions/{id}/fork` | — | `201 {session, fork_context: {text, trimmed}}` | Unknown: `404`. Folder missing: `409 workdir_unavailable` |
| `GET` / `DELETE /api/sessions/{id}/fork-context` | — | `{text, trimmed}` / `204` | No context: `404` / `204` |
| `GET /api/sessions/{id}/agents` | Session id | `[AgentSummary]` with `context_tokens`, `context_tokens_estimated`, `max_context` | Unknown session: `404` (unchanged) |
| `POST /api/agents/{id}/control` | As today | AgentSummary with the new fields | Unchanged (`404`, `409`) |
| `POST /api/sessions/{id}/messages?wait=true` | As today | `agents: [AgentSummary]` with the new fields | Unchanged |
| `reads.goal_versions(db, worker_id)` | Worker id | `list[dict]` ascending | Unknown worker: `[]` |
| `reads.list_frames(rt, session_id, agent_id=None)` | Validated ids | `list[dict]` ascending by event `seq` | Missing PNG: `available: False`. Payload without size: `width`/`height` `None`. Unparseable payload or missing `frame_id`: event skipped and logged at `WARNING` with `seq` |
| `reads.context_sizes(db, session_id)` | Session id | `{agent_run_id: int \| None}` for agents with at least one `llm.usage` | Agents without usage are absent. Non-integer `input_tokens`: `None`. Callers send both cases to `estimate_context` |
| `reads.estimate_context(rt, agent_run_id)` | Agent id | `int \| None` | No stored messages: `None`. Unparseable `summary_json`: summary skipped, logged at `WARNING` with the agent id, estimate over the kept messages |
| `reads.max_contexts(rt, session_id, agent_ids)` | Session id, agent ids | `{agent_run_id: int \| None}` | Session without profile: `None` for agents that are not live |

Field semantics:


- `context_tokens` is the provider's prompt size for the agent's latest LLM call: what the model last saw, after compaction. It excludes the reply's output tokens and does not predict the next call. It can exceed `max_context` if the provider allows it; the UI has an over-100% state for that.
- `max_context` is the window the agent runs against. For an agent that is not live, this is the session's current profile, which may differ from the profile the agent last ran on (see Risks).
- `message_seq` points at the agent's `tool_result` message, the step the web UI's Trace keys on (`seq` in `GET /api/agents/{id}/messages`). Messages are stored at turn end, so a frame from a running turn has `message_seq: null` until then.

## Implementation Phases

### Phase 1 - MVP

- [ ] Failing tests for `reads.goal_versions`, then implement it and add `goal_versions` to `/work`.
- [ ] Failing tests for `reads.list_frames` (ordering, filter, `available`, `message_seq`, legacy payload), then implement it and the `/frames` route with the `agent` query model and `404`/`422` handling.
- [ ] Failing tests for `reads.context_sizes` and `reads.max_contexts` (including that no response contains the API key), then add both fields to `_agent_summary` at all three call sites.
- [ ] Failing tests for `attachments.store_attachment` (traversal and control-character names, clash, size limit with no leftover file, symlinked folder, missing workdir, `is_image`), then implement it and the `PUT /attachments` route.
- [ ] Failing tests for `attachments.delete_attachment` (valid delete, traversal and nested paths, symlink and folder targets left in place, missing file), then implement it and the `DELETE /attachments` route.
- [ ] Failing tests for the projects store, assignment, flags, unread and fork, then implement `projects.py` and the routes; hook session delete.
- [ ] Failing tests for `profile_test.run_test` (both checks pass, each error code, tool check skipped after a failed chat, no key or upstream body in any result), then implement it and the `POST /test` route.
- [ ] Backward-compatibility test: existing route tests pass unchanged, and the field set an old client uses is still present on each response.
- [ ] Agent-isolation check: the diff touches no path under `src/tinycua/` or `src/tinycua-sdk/`, and `cd src/tinycua && uv run pytest` passes.
- [ ] Update `src/tinycua-backend/README.md`.

### Phase 2 - Follow-ups (only if measured need)

- [ ] If `/frames` or `/agents` is slow on long sessions, propose an index on `events(session_id, type, agent_run_id, seq)`. That is a runtime schema migration, so it needs its own spec and the runtime owner's agreement.

## Technical Decisions

1. **Decision**: Implement every addition in `src/tinycua-backend`; change nothing in the agent runtime.
   - **Reason**: The user wants the redesign to leave the TinyCUA agents untouched. Every value is already in the database or reachable through existing read-only members, and `app.py` already reads `rt.db` directly for profiles, approvals and messages.
   - **Alternatives Considered**: New read methods on `WorkStore`, `FrameStore` and `AgentHost` (cleaner ownership, but edits runtime files, and the shared `max_context` helper would have touched the compaction path); client-only reconstruction from the replayed event stream (no backend work, but depends on tool names and result text that are not part of any contract, and replays every event on each page load).
2. **Decision**: Keep the new SQL in one backend module, `reads.py`, not inline in route handlers.
   - **Reason**: It concentrates the backend's dependence on the runtime schema in one file that its tests cover, and keeps `app.py` handlers short (complexity limit in rule 002).
   - **Alternatives Considered**: Inline queries in `app.py` (spreads schema knowledge across handlers).
3. **Decision**: Read goal history from `worker_goals` instead of adding a goal event or table.
   - **Reason**: Every version is already stored append-only with its time and summary. Exposing it is one query, and it survives restarts and page reloads.
   - **Alternatives Considered**: A `goal.updated` SSE event (a runtime change; it also helps only live updates); a separate `/goals` route (one more request for data the Tasks view already fetches with `/work`).
4. **Decision**: Put `goal_versions` inline on `/work` rather than behind a query flag.
   - **Reason**: Goals are short free text and workers revise them a handful of times. The UI always needs the previous version to mark changed lines, so a flag would always be on.
   - **Alternatives Considered**: `?history=true`; returning only the previous version.
5. **Decision**: Build the frame list from persisted `screen.frame` events and link frames to steps through the frame id in `tool_result` text.
   - **Reason**: Events carry the agent, size, time and `seq`, and they are deleted with the session. The capture tool already writes the frame id into its result. Tool calls run in parallel by default, so ordering frames against `tool.started` events is ambiguous.
   - **Alternatives Considered**: Globbing the frames directory (loses size and `seq`); passing the tool call id into the frame event (a runtime and SDK change).
6. **Decision**: Report `context_tokens` as the latest `llm.usage.input_tokens`, and fall back to the compactor's character estimate, flagged with `context_tokens_estimated`, when the provider reports none.
   - **Reason**: It is the model's own count of what it last saw, after compaction, and needs no tokenizer. The UI keeps it live from the `llm.usage` events it already receives.
   - **Fallback**: The user chose an estimate over an empty value, so providers without usage (common for local servers) still get a bar. Reusing `estimate_tokens` keeps the number consistent with when compaction triggers; the flag lets the UI mark it as approximate rather than present it as exact.
   - **Alternatives Considered**: Always estimating (approximate even when the provider reports exact numbers); leaving `context_tokens` `null` without usage (no bar on many local providers); a tokenizer dependency (new dependency, still a guess for unknown models); `input + output` of the last call (mixes in a reply the model has not yet been sent back); a stored column on `agent_runs` (runtime migration).
7. **Decision**: Resolve `max_context` from the live run, else the session's current profile, with a query that never selects the API key.
   - **Reason**: The UI needs the window per agent, and `agent_runs` does not record the profile it was built with. Recording it would be a runtime migration. Avoiding `Sessions.profile_for` keeps the key out of the backend's response path entirely.
   - **Alternatives Considered**: Persisting the profile on `agent_runs` (runtime change); leaving the lookup to the client.

8. **Decision**: Upload attachments as a raw-body `PUT` into `<workdir>/.tinycua/attachments/`, and let the message reference them by path.
   - **Reason**: The main agent's `read` tool already opens workdir files and returns images as image content, so a path in the message text is enough and the agent stays unchanged. A raw body avoids adding `python-multipart`. A fixed hidden folder keeps uploads apart from the user's files.
   - **Delete**: a narrow `DELETE` takes back a file the user removed before sending, so stray uploads don't pile up in the workdir. It accepts only the exact path shape the upload returns, so it cannot become a general file-delete route.
   - **Alternatives Considered**: Multipart upload (new dependency); image content parts in the message (runtime and SDK change to message handling); storing in the data directory (outside the workdir, so the agent's workspace-relative tools cannot open it); the workdir root (mixes uploads into the project).

9. **Decision**: Keep projects and session flags in a backend-owned SQLite file, and implement Fork as a new session plus stored context.
   - **Reason**: The user chose server-side storage; the runtime schema must not change. A separate file keeps ownership clear and is safe to delete. Copying runtime rows would be a runtime write outside its own APIs.
   - **Alternatives Considered**: A table in the runtime database (shared schema ownership, runtime migration); browser storage (lost across browsers); a full row-copy fork.

10. **Decision**: Test a saved profile with two streamed chat-completion requests sent by `httpx`, outside the runtime's LLM gate, and store nothing.
   - **Reason**: Agents call the endpoint through OpenAI-compatible streamed chat completions with tools, so a streamed request with one tool catches the failures agents hit: wrong model name, rejected key, servers that break streaming, and models that answer in text instead of calling tools. `httpx` and the `upstream_transport` hook already serve `/models`, so tests script the upstream without a server. Keeping it out of the gate means a test never waits behind a long agent run.
   - **Alternatives Considered**: Calling the SDK's chat-completions client (the exact agent path, but no transport hook for tests and harder error mapping); non-streamed requests (miss servers that break only when streaming); testing unsaved form values (the profile already stores the key, and saving first keeps one validation path); taking a gate slot (the test could wait minutes behind running agents).

## Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| A runtime change to the schema, event payloads or the capture result text silently breaks a backend read | Medium | Medium | Backend tests seed data only through public runtime calls (`WorkStore.set_goal`, `FrameStore.save`, `EventBus.publish`, `AgentHost.append_message`) and assert the new fields, so such a change fails the backend suite. The README states which runtime data the API reads |
| The provider omits usage, so `context_tokens` must be estimated | Medium | Medium | Character estimate with `context_tokens_estimated: true`; the UI labels it approximate. It omits the system prompt, so it reads low |
| Estimating loads whole transcripts on every `/agents` call for providers without usage | Medium | Low | Only agents without a usable `input_tokens` are estimated, and only messages after the latest compaction are counted; if it shows up in profiling, cache per agent by latest message `seq` |
| Event scans grow with long sessions (thousands of `llm.usage` events) | Medium | Low | Queries filter on the indexed `session_id`. An index would be a runtime migration, so it is proposed separately only if measured (Phase 2) |
| `max_context` of an ended agent is wrong after the session's profile changed | Low | Low | Documented semantics. Persisting the profile per agent would need a runtime change and its own spec |
| `context_tokens` rarely reaches the UI's 80% threshold, because compaction aims for about 60% of the window by its own character estimate | Medium | Low | Expected behaviour; noted for the web UI, which may want a 60% marker |
| Large `goal_versions` payloads if a Digester rewrites a long goal many times | Low | Low | Goals are bounded in practice. Add a flag only if `/work` size becomes a measured problem |
| Attachment delete used to remove a user's file | Low | High | Path must match the exact upload pattern; target must be a regular file directly inside the resolved attachments folder, checked with `lstat`; tests that a workdir file and a planted symlink both survive |
| Path traversal or symlink escape through the upload | Low | High | Name reduced to a sanitised base name; containment check on the resolved path; `O_NOFOLLOW` and `O_EXCL`; tests for `../`, absolute names, separators and a symlinked attachments folder |
| Disk filled by large or repeated uploads | Low | Medium | 10 MB per request; loopback-only server; the folder is visible in the workdir for manual cleanup |
| Uploads show up in the user's git status | High | Low | README documents the folder and the optional `.gitignore` line; the backend never edits the user's `.gitignore` |
| The two databases drift (a session deleted by the CLI keeps its flags) | Medium | Low | Listing ignores flags without a runtime session and removes them in the same assignment pass |
| Concurrent writes to `backend.sqlite3` | Low | Low | Single server process; WAL mode; each route uses one short transaction |
| Fork context is large and costs tokens | Medium | Low | Trimmed to a quarter of the window; the UI can clear it |
| The test's request differs from the SDK's, so a profile passes the test but fails in agents | Medium | Medium | Request mirrors the agent form (streamed chat completions, `tools` array); the manual test compares results with real agent runs; revisit if they disagree |
| A test competes with running agents on a small local server | Medium | Low | Short `max_tokens`; the UI shows it as a user action; it never takes a gate slot, so agents keep their own limit |
| The test spends tokens on a paid endpoint | Low | Low | Two requests of at most 80 output tokens, only on the user's click |
| A backend read accidentally writes runtime state | Low | High | `reads.py` uses only `fetch_one`/`fetch_all` and read-only members; review checks that no write method (`execute`, `set_goal`, `save`, `publish`) is called from it |
