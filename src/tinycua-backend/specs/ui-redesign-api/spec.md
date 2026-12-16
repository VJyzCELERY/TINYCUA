# Feature Specification: Backend API Additions for the Web UI Redesign

**Status**: Draft
**Created**: 2026-12-10
**Last Updated**: 2026-12-11
**Subproject(s) Affected**: `src/tinycua-backend` only. `src/tinycua` (the agent runtime) and `src/tinycua-sdk` are not modified.
**Primary Issue**: [NEEDS CLARIFICATION: no GitHub issue or local `/issue` bundle exists yet; create one (or attach this to the web UI redesign's issue) before implementation]

## Problem Statement

- **Goals**:
  - Let a client read every prior goal text of a worker, so the web UI can band goal revisions and mark changed lines (redesign FR-008).
  - Let a client list every stored screen frame of a session or one agent, including frames captured before the page was opened, with the trace step that captured each (redesign FR-011, FR-015).
  - Let a client read each agent's current context size and the context window it runs against, so the web UI can draw a context bar without replaying the whole event stream (redesign FR-005).
  - Let a client attach files and images to a message by uploading them into the session workdir, where the main agent already reads files with its existing tools (redesign FR-033).
  - Let a client group sessions into projects (an environment: name, workdir, default model profile, default approval mode), keep per-session pinned, archived and unread state, and fork a session (redesign FR-038 to FR-042).
  - Let a client check that a saved model profile works before a session depends on it: that the model answers, and that it returns tool calls in the form agents need (redesign FR-060).
  - Keep every change additive: existing fields, routes, status codes and event payloads stay as they are.
- **Gaps** (as of `cb6ee2c1`):
  - `GET /api/sessions/{id}/work` returns only the latest `goal`, `goal_version` and `goal_summary`, although the store already keeps every version in `worker_goals`.
  - Frames are discoverable only as live `screen.frame` events or by replaying the full event stream; `GET /api/sessions/{id}/screen.png` returns only the newest one. Nothing links a frame to the transcript message (`seq`) that returned it.
  - Context size is only implicit in `llm.usage` events. The web UI sums them as cumulative spend, which is not the current context. `max_context` is on the model profile, not on the agent, and the session's profile can change after an agent was built.
  - The only profile check is `GET /api/model-profiles/{id}/models`, which proves the endpoint lists models. A wrong model name, a server that rejects the request, or a model that never returns tool calls shows up only when the first agent fails.
- **Non-Goals**:
  - Any change to the agent runtime (`src/tinycua`) or SDK: no edits to agents, roles, tools, prompts, compaction, the event bus, stores or schema, including refactors.
  - New SSE event types or changes to existing event payloads. Live updates keep coming from `goal_version` changes on `/work` refetches, `screen.frame` and `llm.usage`.
  - Recording who wrote a goal version, diffing goal texts on the server, or storing goal history anywhere new.
  - Thumbnails, paging, or changes to frame retention.
  - Copying agents, messages, tasks or facts when forking; a fork is a new session plus stored context text.
  - Per-user state: the server has one local user, so flags are global to the server.
  - Sending attachments as image content parts or any new message shape: attachments are only paths in the existing message text. Listing uploaded attachments, deleting any file outside the attachments folder, and automatic clean-up of old attachments.
  - Changing compaction, its threshold, or how tokens are counted.
  - CLI commands for the new data.
  - Storing connection-test results, testing unsaved profile values, or changing a profile from a test result (for example guessing `max_context` or the vision flag).
  - Fixing the existing gap that a deleted session's `worker_goals`, `tasks` and `facts` rows are not removed (tracked as a separate follow-up).
- **Constraints**:
  - Responses stay JSON with the existing error body (`{"error": {"code", "message"}}`) and codes.
  - Request and response models stay in pydantic and input is validated at the boundary (`src/tinycua-backend/AGENTS.md`).
  - No database migration is needed for the MVP; every value is derived from tables that already exist.
  - All new code lives in `src/tinycua-backend`. It may read the runtime's database and call existing read-only runtime members, but it must not write runtime state except by creating sessions through the existing session-creation call, and must not change any runtime file. The other writes are the attachment upload and delete, which only create or remove a single file directly under `<workdir>/.tinycua/attachments/`, never the database or the data directory.
  - Projects, session flags and fork context live in a backend-owned SQLite file in the data directory, separate from the runtime's database; the runtime schema is not changed.
  - No new dependency: the upload takes the raw request body, so `python-multipart` is not added.
  - The server has no authentication and binds to loopback; nothing here changes that.

## User Scenarios & Testing

### Primary Scenario

A developer reopens a session in the web UI an hour after starting it. The Tasks view fetches `/work` and shows that Worker 3fa1's goal is on version 3, with versions 1 and 2 listed and the lines changed in each revision marked, although the page was not open when the Information Digester revised the goal. The Agents view shows a Task Executor at 84% of its 32,768-token window. The Screen view loads that executor's filmstrip of 40 frames from one request; clicking a frame opens the trace at the tool-result message that returned it.

### Attachment Scenario

The developer drops `login-error.png` and `notes.md` onto the composer. The UI uploads each file, receives `.tinycua/attachments/20261211-142301-login-error.png` and `.tinycua/attachments/20261211-142301-notes.md`, and sends the typed message followed by an "Attached:" list of those paths. The main agent opens both with its existing `read` tool; on a vision profile it sees the image.

### Project Scenario

The developer creates project "tinycua" for `/Users/dev/tinycua` with a local Qwen profile and Ask mode, then adds two sessions from it; both inherit the folder, profile and mode. They pin one, archive an old one, and fork "Login bug repro"; the fork appears in the same project as "Login bug repro (fork)" with the earlier main-agent conversation stored as context for its first message. After a server restart and in another browser, the projects, pins and archive state are unchanged.

### Project Edge Cases

- Server upgraded with existing sessions: each is assigned on first listing to the project for its workdir (created and named after the folder if missing); sessions in a folder the runtime created under the data directory go to the built-in "Scratch" project.
- Two projects for the same workdir are allowed; moving a session is allowed only between projects with the same workdir (or between scratch sessions and "Scratch").
- A project's workdir removed from disk: the project is still listed with `workdir_exists: false`, and creating a session in it gives `409 workdir_unavailable`.
- Deleting a project that still has sessions, archived ones included: `409 project_not_empty` with the count.
- Archiving a session with live agents: `409 session_live`.
- A session deleted through the existing `DELETE /api/sessions/{id}`: its flags and fork context are removed with it.
- Forking a session whose main agent has no messages yet: the fork is created with empty context and `trimmed: false`.

### Attachment Edge Cases

- A file name with `../`, a slash, a NUL or control character, or only dots is rejected with `422`; the stored name never comes from an unchecked path.
- Two uploads of the same name in the same second get distinct stored names.
- A body over the size limit is rejected with `413` without leaving a partial file.
- An empty body is rejected with `422`.
- The session's workdir no longer exists or is not writable: `409 workdir_unavailable`, and nothing is created outside it.
- `.tinycua/attachments` exists as a symlink or a file: rejected with `409`, so the upload can never escape the workdir.
- The user removes an attachment chip before sending: the UI deletes that stored file. A delete whose path has `..`, is absolute, names a sub-folder, or points at anything but a regular file directly inside `.tinycua/attachments/` is rejected with `422`, so the route can never delete a user file. Deleting a file that is already gone gives `404`.

### Acceptance Scenarios

1. **Given** a worker whose goal was set three times, **When** the client calls `GET /api/sessions/{id}/work`, **Then** that worker's entry has `goal_versions` with versions 1, 2 and 3 in ascending order, each with its own goal text, summary and creation time, and `goal`, `goal_version` and `goal_summary` equal version 3's values.
2. **Given** a worker with no goal yet, **When** the client calls `/work`, **Then** `goal_versions` is `[]` and the existing fields are `null` as today.
3. **Given** an agent that captured five frames, **When** the client calls `GET /api/sessions/{id}/frames?agent=<agent id>`, **Then** the response lists those five frames oldest first, each with `frame_id`, `agent_run_id`, `width`, `height`, `created_at`, `event_seq` and `message_seq`.
4. **Given** a frame whose capturing turn has ended, **When** it is listed, **Then** `message_seq` is the `seq` of that agent's tool-result message that returned the frame, and `GET /api/agents/{agent id}/messages` contains a message with that `seq`.
5. **Given** a frame whose capturing turn is still running, **When** it is listed, **Then** `message_seq` is `null`, and a later request returns the `seq` once the turn's messages are stored.
6. **Given** a frame whose PNG was removed by retention, **When** it is listed, **Then** it appears with `available: false`, and `GET /api/frames/{frame_id}.png` returns `404` as today.
7. **Given** a session with frames from two agents, **When** the client calls `/frames` without `agent`, **Then** the frames of both agents are returned in capture order.
8. **Given** an agent whose latest LLM call reported `input_tokens: 27500` on a profile with `max_context: 32768`, **When** the client calls `GET /api/sessions/{id}/agents`, **Then** that agent's summary has `context_tokens: 27500`, `context_tokens_estimated: false` and `max_context: 32768`.
9. **Given** an agent with no stored messages and no `llm.usage` event, **When** its summary is returned, **Then** `context_tokens` is `null` and `context_tokens_estimated` is `false`.
9a. **Given** an agent on a provider that reports no usage (no `llm.usage` event, or `input_tokens` missing or `null`), with stored messages, **When** its summary is returned, **Then** `context_tokens` is the character-based estimate of the messages the model would be sent (about four characters per token) and `context_tokens_estimated` is `true`.
10. **Given** an existing client that ignores unknown fields, **When** it calls `/work`, `/agents`, `POST /api/agents/{id}/control` or `POST /messages?wait=true`, **Then** every field it used before is present with the same meaning.
11. **Given** a saved profile whose model answers and returns a tool call, **When** the client calls `POST /api/model-profiles/{id}/test`, **Then** the response is `200` with `chat.ok` and `tool_call.ok` both `true`, each with its latency in milliseconds.
12. **Given** a profile whose model answers but replies with text instead of a tool call, **When** it is tested, **Then** `chat.ok` is `true` and `tool_call.ok` is `false` with error code `no_tool_call`.
13. **Given** a profile whose endpoint rejects the API key, **When** it is tested, **Then** `chat.ok` is `false` with error code `auth_failed`, `tool_call.ok` is `null` (not run), and no part of the key appears in the response.
14. **Given** a profile whose endpoint is down, **When** it is tested, **Then** the response is `200` with `chat.ok` `false` and error code `unreachable`, and nothing is stored.

### Edge Cases

- `/frames` for an unknown session: `404 not_found` ("session not found").
- `/frames?agent=` naming an agent that does not exist or belongs to another session: `404 not_found` ("agent not found").
- `/frames?agent=` with an empty or malformed value: `422 invalid_input`.
- Session with no frames: `200` with `[]`.
- A stored frame event whose payload lacks `width` or `height` (older data): the frame is listed with those fields `null`.
- The frame id appears in a later message as well (for example the model quoting it): `message_seq` is the earliest tool-result message that contains it.
- A goal written before summaries existed (`summary = ''`): that version's `goal_summary` is its first sentence, the same fallback the current `goal_summary` uses.
- LLM provider that reports no usage, or reports `input_tokens` missing, `null` or not an integer: `context_tokens` falls back to the runtime compactor's character-based estimate (about 4 characters per token, `tinycua.runtime.compaction.estimate_tokens`) of the agent's current compacted view, and `context_tokens_estimated` is `true` so the client can label it approximate. The estimate does not include the system prompt, which is not stored with the transcript, so it reads somewhat low.
- An agent with neither usage nor stored messages: `context_tokens` is `null` and `context_tokens_estimated` is `false`.
- A provider that reports usage for some calls only: the latest call decides. If its `input_tokens` is an integer the value is exact; otherwise it is estimated.
- After compaction the next call's `input_tokens` drops; `context_tokens` follows it down, because it reports the latest call.
- Session switched to another model profile after an agent ended: that agent's `max_context` is the window it last ran with if it is live, otherwise the session's current profile's (see design).
- Session without a model profile: `max_context` is `null` for agents that are not live.
- Deleting a session removes its frame events with it (existing cascade); `/frames` then returns `404` for the session.
- Connection test on an unknown profile: `404 not_found`.
- Model name the endpoint does not know: `chat.ok` `false` with `model_not_found` when the endpoint answers `404`, otherwise `upstream_status` with the HTTP status.
- A local model that takes long to load on its first request: each check waits up to 60 seconds before `timeout`.
- Endpoint returns HTML, a non-JSON body, or a stream that ends without a choice: `bad_response`.
- Model returns a tool call with unparseable arguments: `tool_call.ok` `false` with `bad_tool_arguments`, because agents would fail the same way.
- Two tests of the same profile at once: both run; nothing is shared or stored.
- A test while agents are running on the same endpoint: it runs outside the agents' parallel-call limit and may slow them; the response is unaffected.

## Requirements

### Functional Requirements

- **FR-001**: Each worker entry of `GET /api/sessions/{id}/work` MUST include `goal_versions`, a list of `{version, goal, goal_summary, created_at}` objects for every stored goal version of that worker, in ascending `version` order, `[]` when no goal is set.
- **FR-002**: The last element of `goal_versions` MUST equal the entry's existing `goal`, `goal_version` and `goal_summary`; those existing fields MUST keep their current names, types and `null` behaviour.
- **FR-003**: `goal_summary` in each version MUST use the same fallback as today's current summary (first sentence of the goal) when the stored summary is empty.
- **FR-004**: A new `GET /api/sessions/{id}/frames` MUST return every stored `screen.frame` of the session, oldest first, as `{frame_id, agent_run_id, width, height, created_at, event_seq, message_seq, available}`.
- **FR-005**: `/frames` MUST accept an optional `agent` query parameter that limits the list to one agent of that session, returning `404 not_found` for an agent that is unknown or belongs to another session.
- **FR-006**: `event_seq` MUST be the `seq` of the frame's persisted `screen.frame` event, usable as the SSE `since` cursor.
- **FR-007**: `message_seq` MUST be the `seq` of the capturing agent's earliest stored tool-result message that returned the frame, or `null` while that message is not stored.
- **FR-008**: `available` MUST be `true` exactly when `GET /api/frames/{frame_id}.png` would serve the PNG.
- **FR-009**: AgentSummary MUST gain `context_tokens` (integer or `null`) and `context_tokens_estimated` (boolean). When the agent's most recent `llm.usage` event has an integer `input_tokens`, `context_tokens` MUST be that value and `context_tokens_estimated` `false`. Otherwise, if the agent has stored messages, `context_tokens` MUST be `estimate_tokens` over the agent's current compacted view (the latest compaction summary, if any, followed by the stored messages after it) and `context_tokens_estimated` `true`. With neither, `context_tokens` MUST be `null` and `context_tokens_estimated` `false`. Computing the estimate MUST only read runtime state.
- **FR-010**: AgentSummary MUST gain `max_context` (integer or `null`): the context window, in tokens, the agent runs against, so the client needs no profile lookup.
- **FR-011**: The new AgentSummary fields MUST appear everywhere AgentSummary is returned today: `GET /api/sessions/{id}/agents`, `POST /api/agents/{id}/control` and the `agents` list of `POST /api/sessions/{id}/messages?wait=true`.
- **FR-012**: All additions MUST be documented in `src/tinycua-backend/README.md` (API reference) and appear in `/openapi.json`.
- **FR-013**: The change MUST NOT modify any file under `src/tinycua` or `src/tinycua-sdk`, and the new endpoints MUST only read runtime state, with two exceptions: the attachment upload and delete (FR-014, FR-029) touch only files directly in the session's `.tinycua/attachments/` folder, and project session creation and fork (FR-022, FR-027) create sessions only through the runtime's existing session-creation call, as `POST /api/sessions` does today.
- **FR-014**: A new `PUT /api/sessions/{id}/attachments?name=<file name>` MUST store the raw request body as a new file under `<workdir>/.tinycua/attachments/` of that session and return `201` with `{path, name, size, content_type, is_image}`, where `path` is relative to the workdir.
- **FR-015**: The stored name MUST be derived only from the base name of `name`, reduced to letters, digits, `.`, `-` and `_`, prefixed with a UTC timestamp, and made unique; the file MUST be created exclusively (never overwriting) and its resolved path MUST lie inside the workdir. Invalid names MUST give `422 invalid_input`.
- **FR-016**: Bodies larger than 10 MB (the size `read` accepts for images) MUST be rejected with `413 too_large` before anything is kept on disk; empty bodies MUST give `422`. Unknown sessions MUST give `404`.
- **FR-017**: `is_image` MUST be `true` exactly for `png`, `jpg`, `jpeg`, `webp` and `gif` extensions (the types `read` returns as images); other types are stored as-is and are not executed or parsed.
- **FR-018**: A missing or unwritable workdir, or an attachments path that is a symlink or not a directory, MUST give `409 workdir_unavailable` and write nothing.
- **FR-019**: Projects, session flags and fork context MUST be stored by the backend in its own SQLite file in the data directory, never in the runtime's database, and MUST survive server restarts.
- **FR-020**: `GET /api/projects` MUST list projects as `{id, name, workdir, default_profile_id, default_approval_mode, session_count, archived_count, live_count, needs_you_count, workdir_exists, created_at, updated_at}`, where `workdir` is `null` for the built-in "Scratch" project. `POST /api/projects` MUST create one from `{name, workdir, default_profile_id?, default_approval_mode}`, validating `workdir` with the same rules as session creation and `default_profile_id` as an existing profile (`422` otherwise).
- **FR-021**: `PATCH /api/projects/{id}` MUST update `name` and the defaults, and MUST refuse a `workdir` change once the project has sessions (`422`). `DELETE /api/projects/{id}` MUST return `409 project_not_empty` with the session count while any session (archived included) belongs to it, and the "Scratch" project MUST NOT be deletable.
- **FR-022**: `POST /api/projects/{id}/sessions` MUST create a session through the runtime's existing session creation, in the project's workdir (Scratch: a fresh folder, as today) with the project's defaults unless `model_profile_id` or `approval_mode` is given, and return the session with its flags.
- **FR-023**: Every session without a backend record, including those created through the existing `POST /api/sessions` or the CLI, MUST be assigned before any project or session listing returns: to the oldest project with the same workdir, else to a new project named after the folder, else (workdir inside the data directory) to "Scratch".
- **FR-024**: `GET /api/projects/{id}/sessions?archived=<bool>` MUST return the project's session rows (default unarchived) with `{project_id, pinned, archived, unread, forked_from}` added, pinned first, then by `updated_at` descending.
- **FR-025**: `PATCH /api/sessions/{id}/flags` MUST accept any of `{pinned, archived, unread, project_id}`. `archived: true` MUST give `409 session_live` while the session has live agents; `project_id` MUST name a project with the same workdir (`422` otherwise). Unknown session or project: `404`.
- **FR-026**: `unread` MUST be `true` when set by the client, or when the session has an `approval.requested`, `worker.finished` or main-agent `agent.status` event newer than its last-viewed point. `POST /api/sessions/{id}/viewed` MUST move the last-viewed point to the session's latest event and clear the flag.
- **FR-027**: `POST /api/sessions/{id}/fork` MUST create a new session in the same project with the same workdir, profile and approval mode, titled "<title> (fork)", record `forked_from`, and store fork context: the main agent's user and assistant message texts in order, trimmed from the oldest so it fits a quarter of the new session's `max_context` (estimated at four characters per token; 8,000 tokens without a profile). It MUST return `{session, fork_context: {text, trimmed}}`, MUST NOT copy any runtime row, and MUST NOT send a message. `GET` and `DELETE /api/sessions/{id}/fork-context` MUST read and clear it.
- **FR-028**: The existing `DELETE /api/sessions/{id}` MUST also remove the session's flags and fork context. No project or flag response may include a model profile's API key.
- **FR-029**: `DELETE /api/sessions/{id}/attachments?path=<path>` MUST delete one stored attachment and return `204`. `path` MUST be exactly a path FR-014 can return: `.tinycua/attachments/<file name>`, with no other separators, no `..`, and a name that passes FR-015's character rules; anything else MUST give `422 invalid_input`. The resolved target MUST be a regular file (not a symlink or folder) directly inside the session's resolved attachments folder; otherwise `422`. A missing file gives `404`; an unknown session `404`; a missing workdir or symlinked attachments folder `409 workdir_unavailable`. It MUST NOT delete anything else. The backend cannot tell whether a message already referenced the file; the UI only calls it for chips removed before sending.
- **FR-030**: A new `POST /api/model-profiles/{id}/test` MUST run two checks against the saved profile, in order, and return `200` with `{chat, tool_call}`, each `{ok, latency_ms, error}` where `error` is `null` or `{code, message}`. Unknown profiles MUST give `404 not_found`. A failed check is a `200` result, not an HTTP error.
- **FR-031**: The `chat` check MUST send one short chat completion to the profile's endpoint and model, in the same request form agents use (OpenAI-compatible chat completions, streamed), and pass when a non-empty reply arrives. The `tool_call` check MUST run only after `chat` passes, offer one tool with one string parameter, and pass when the reply contains a call to that tool whose arguments parse as a JSON object. When `chat` fails, `tool_call` MUST be `{ok: null, latency_ms: null, error: null}`.
- **FR-032**: Each check MUST time out after 60 seconds. Errors MUST map to the codes `unreachable`, `timeout`, `auth_failed` (HTTP 401 or 403), `model_not_found` (HTTP 404), `upstream_status` (other HTTP errors, with the status in the message), `bad_response`, `no_tool_call` and `bad_tool_arguments`. The message MUST be short, written by the backend, and MUST NOT include the API key, request headers or the upstream response body.
- **FR-033**: The test MUST NOT store anything, write runtime state, publish events, or change the profile. It MUST NOT take a slot of the agents' parallel-call limit.

### Key Entities

- **Goal version**: one stored revision of a worker's goal (`worker_goals` row): version number, full text, summary and creation time. Belongs to one worker; versions are append-only.
- **Frame entry**: one stored screen capture of an agent, identified by `frame_id`; joins the `screen.frame` event (agent, size, time, event `seq`), the PNG file (availability) and the agent's tool-result message (`message_seq`).
- **Project**: a backend-stored environment grouping sessions; has a name, a workdir (`null` for Scratch), a default profile and a default approval mode.
- **Session flags**: a backend-stored record per session: project, pinned, archived, manual unread, last-viewed event `seq`, `forked_from`, and optional fork context.
- **Attachment**: a file a client uploaded for a session, stored under `<workdir>/.tinycua/attachments/` with a sanitised unique name; referenced from a message only by its workdir-relative path. Not recorded in the database.
- **Connection test result**: the outcome of one test request, returned and not stored: a `chat` and a `tool_call` check, each passed, failed or not run, with latency and an error code.
- **Agent context size**: the latest provider-reported prompt size of one agent and the context window it runs against; derived from `llm.usage` events and the model profile.

## Success Criteria

- [ ] A web client can render all prior goal versions of every worker from one `/work` request after a page reload.
- [ ] A web client can build a complete per-agent frame timeline, with links to trace messages, from one `/frames` request after a page reload.
- [ ] A web client can draw every agent's context bar from one `/agents` request, without replaying events or fetching model profiles.
- [ ] The existing backend test suite passes unchanged, and existing response fields keep their values.
- [ ] A web client can upload a file and send a message whose path the main agent opens with `read`, with no runtime change.
- [ ] No upload request can create or overwrite a file outside `<workdir>/.tinycua/attachments/`, and no attachment delete can remove anything except one regular file directly inside it.
- [ ] Projects, pins, archive and unread state survive a server restart and are the same in a second browser.
- [ ] Every pre-existing session appears under a project after upgrade without user action.
- [ ] A fork creates a new session with context and leaves the original session's rows byte-for-byte unchanged.
- [ ] A profile with a wrong model name, a bad key, or a model without tool calls is reported as failing by one test request, before any session uses it.
- [ ] The README API reference documents all additions.
- [ ] `git diff --stat` of the change lists no path under `src/tinycua/` or `src/tinycua-sdk/`, and the runtime's own test suite passes unchanged.

## Testing Plan

### Unit Tests

All unit tests live in `src/tinycua-backend/tests/` and exercise the backend's read functions against a runtime opened on a temporary data directory, seeded through existing public runtime calls.

- Goal history read: no goal, one version, several versions in order, legacy empty summary falls back to the first sentence.
- Frame listing: ordering, `agent` filter, missing PNG gives `available: false`, `message_seq` resolved, `null` while not stored, earliest tool message wins over later mentions, payload without size.
- Attachment storage: name sanitising (traversal, separators, control characters, dots only, empty), timestamp prefix and uniqueness, exclusive create, size limit with no partial file left, `is_image` by extension, symlinked or file-typed attachments path, missing workdir.
- Attachment delete: valid path removed; `..`, absolute, nested, backslash and bad-character paths rejected; symlink and folder targets rejected and left in place; missing file `404`; symlinked attachments folder `409`.
- Project store: create, validate workdir and profile, rename, defaults, workdir change refused with sessions, delete refused when not empty, Scratch not deletable, counts.
- Assignment: legacy sessions by workdir, new project named after the folder, data-directory sessions to Scratch, idempotent on repeated listing.
- Flags: pin ordering, archive refused while live, move only to same-workdir projects, unread from manual flag and from each qualifying event type, `viewed` clears it.
- Fork: settings copied, title, `forked_from`, context order and roles, trimming to budget with `trimmed`, no profile budget, empty main agent, original rows unchanged.
- Connection test: both checks pass; text reply without a tool call gives `no_tool_call`; tool call with non-JSON arguments gives `bad_tool_arguments`; `401`, `403`, `404`, `500`, connection refused, timeout and HTML body map to their codes; `tool_call` not run after a failed `chat`; the API key and upstream body never appear in the result.
- Context lookup, reported path: latest `llm.usage` per agent wins over earlier ones, an integer `input_tokens` gives `context_tokens_estimated: false`, and a later reported value replaces an earlier estimate.
- Context lookup, estimated path: no `llm.usage` event, `input_tokens` missing, `null` or a string each give `estimate_tokens` of the compacted view with `context_tokens_estimated: true`; a compaction row makes the estimate start from its summary and skip messages up to `upto_seq`; image parts count the compactor's fixed image cost; no messages and no usage gives `null` and `false`; the estimate equals `estimate_tokens` called directly on the same messages.
- Context lookup, other: live agent's `max_context` vs. stored session profile, session without profile, and the profile's API key never appears in any response.

### Integration Tests

- `GET /work` through the FastAPI test client after three `set_goal` calls returns `goal_versions` consistent with the existing fields.
- `GET /frames` after `FrameStore.save` for two agents, with and without `agent`; unknown session and agent give `404`; agent from another session gives `404`; empty `agent` gives `422`.
- `GET /agents`, `POST /control` and `POST /messages?wait=true` with the SDK's scripted test model (which reports `input_tokens: 10`) return `context_tokens`, `context_tokens_estimated: false` and `max_context`. The same routes with a scripted model that reports no usage return an integer `context_tokens` and `context_tokens_estimated: true`, and the runtime database is unchanged by the call.
- Project and flag routes through the test client, including `404`, `409` and `422` cases, and that deleting a session removes its flags.
- `POST /fork` then `GET`/`DELETE /fork-context`.
- `POST /api/model-profiles/{id}/test` through the test client with the existing `upstream_transport` hook serving scripted streams: passing and failing results, `404` unknown profile, and that profiles, sessions and events are unchanged afterwards.
- `PUT /attachments` through the test client: `201` body and file contents; `404` unknown session; `413`, `422` and `409` cases; the file lands only under the temporary workdir. `DELETE /attachments` with an uploaded path gives `204` and removes it; a path to a workdir file outside the folder gives `422` and the file survives.
- Existing route tests pass without modification (backward compatibility).
- `cd src/tinycua && uv run pytest` passes with no runtime file changed (agent isolation).

### Manual Tests

- Run a CUA session against a real model server, reload the web UI mid-run and after it ends, and check that the filmstrip, goal revisions and context bars match the trace.
- Test a profile against a real local model server (one tool-capable model, one without tool support, one stopped server) and check each result against what an agent run on that profile does.
- Attach a screenshot and a Markdown file in the web UI on a vision profile and on a text-only profile, and check that the main agent reads them.
