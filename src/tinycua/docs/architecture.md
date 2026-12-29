# TinyCUA runtime architecture

TinyCUA decomposes *context exposure*: every model call sees only what one
role needs. A persistent **main agent** talks to the user and controls
long-running **workers**. Each worker is an **Information Digester** loop that plans
and delegates to short-lived subagents; checkers inside delegation chains
judge the work and hand it to fresh agents. See
[roles.md](roles.md) for the roles and their tools.

```text
src/tinycua-sdk      Agent loop library: AgentRun (pause, resume, steer, cancel, hooks)
src/tinycua          Runtime: store, event bus, LLM gate, roles, tools, sandbox, CUA
src/tinycua-backend  FastAPI REST + SSE server and the `tinycua` CLI client
src/tinycua-web      React + Vite + Tailwind UI served by the backend
```

## Components

| Component | Module | Responsibility |
|---|---|---|
| `AgentRun`, `LoopHooks` | `tinycua_sdk/agent/run.py` | One controllable agent conversation as a background task. Pauses and applies steer messages at checkpoints between turns. Hooks: `llm_slot`, `before_llm`, `before_tool`, `after_tool`, `on_event`, `on_turn_end`. Safety stops: `no_progress` (the same tool calls repeated) and `max_iterations`. A `can_end_run` tool's `StopRun(reply, result=None, append=True)` ends the run with `reply` as result; `append=False` skips the final assistant message. |
| `AgentHost`, `AgentSpec` | `runtime/agents.py` | Every agent is one `agent_runs` row. `start` loads the stored history, appends new messages and runs an `AgentRun` whose hooks persist each turn, publish events, take an LLM gate slot and apply the approval guard. Also `pause`/`resume`/`steer`/`cancel`/`wait`/`recover`. The LLM turn cap per start is `AgentSpec.max_iterations` or, when unset, `AgentHost.max_iterations` from the `max_iterations` setting (default `0` = no limit, run as `sys.maxsize` turns because the SDK has no unlimited value). `AgentSpec.turn_budget` is a soft budget: after N and 2N LLM turns of one start the run is steered with "You have used N turns. <budget_note>"; it never stops the run. The Task Executor has 60 (write your report), the Result Reviewer 30 (give your verdict); other roles none. |
| `EventBus` | `runtime/events.py` | Persists an event (assigning `seq`), then broadcasts it to subscribers. Ephemeral events (`llm.delta`, `llm.tool_delta`) are broadcast with `seq = null` and never replayed. `subscribe(since)` replays and then follows live without duplicates. |
| `LLMGate` | `runtime/gate.py` | Live-resizable FIFO semaphore around every LLM call (`max_parallel_llm`, default 1). The main agent uses a priority lane that is served first. |
| `Compactor` | `runtime/compaction.py` | Deterministic, no-LLM compaction in the style of VCC (see below). Installed as `host.view_builder`. |
| Memory tools | `runtime/memory.py` | `recall`, `pin`, `mark` for every agent; transcript search over FTS5 (`messages_fts`). |
| `Runtime` | `runtime/app.py` | Assembly for one data directory: opens the database, builds every component, runs recovery and the sandbox probe. The single entry point for servers and scripts. `apply_settings` (also run at open) resizes the LLM gate and sets the turn cap of agent runs started afterwards. |
| `Conductor` | `runtime/conductor.py` | Runs main-agent turns per session (one at a time, per-session lock), gives main its worker tools and a status block (`Working folder: <session workdir>`, then `Workers:` with stale workers marked), and runs a report turn when a worker ends. `continue_worker` and `cancel_worker` are shared by main's tools and the API. `rewind` takes the session back to before one of the user's messages (see [Rewind](#rewind)). |
| `SessionControl` | `runtime/control.py` | Interrupt-pause and auto-resume around a main turn; `hold` and `release` for explicit pauses; `forget` drops agents deleted by a rewind from the interrupt list. |
| Rewind | `runtime/rewind.py` | Stored-state half of a rewind: finds the rewind point and the agents started since, restores their file changes, and deletes the history after the point. |
| `Workers` | `runtime/worker.py` | Starts, continues and cancels Information Digesters (`cancel_worker` cancels the whole tree, live or not), builds every worker agent's spec (`spec_for`), runs delegations and delegation chains (rounds, caps, task status), appends the files each subagent changed to its result, and answers `task_trace`. |
| Verdict and handoff tools | `runtime/handoff.py` | `propose_tasks`, `approve_plan`, `revise_plan`, `approve_result`, `request_fix`, `request_replan`, `declare_blocker` for agents inside a chain; a valid call records the verdict or plan that the chain runner reads after the run and returns the SDK's `StopRun`, which ends the run right after the tool. |
| `WorkStore` | `runtime/work.py` | Worker goal versions (full content and short summary), facts and tasks, plus the tools that edit them. |
| Supervision | `runtime/supervision.py` | `list_agents`, `read_transcript`, `search_transcripts`, `ask_agent`, scoped to the agents a supervisor may see. |
| Roles | `roles/registry.py` | Role table (prompt, tool kinds, sandbox flag, priority) and `build_spec`. |
| `Approvals` | `runtime/approvals.py` | `before_tool` guard that parks gated calls in `ask` sessions until the user decides. |
| `Questions` | `runtime/questions.py` | In-memory pending `ask_user` calls; its `intercept` runs before the approval guard and waits for the user's answer (see [ask_user questions](#ask_user-questions)). |
| `ChangeLog` | `runtime/changes.py` | Content-addressed before/after blobs plus a unified diff for every real file change; revert. |
| `Workspace` | `tools/workspace.py` | Path confinement to the session directory, the fresh-read rule (an existing file must be read before it is overwritten), and the copy-on-write sandbox view. |
| `bash`, sandbox | `tools/shell.py` | Shell commands; sandboxed agents run under a bubblewrap overlay. `probe_sandbox` runs at startup. |
| Process tools | `tools/process.py` | `AgentProcesses`: an agent's background processes (`process_start/output/stop/list`), logged to `<data>/outputs/<agent>/proc-<n>.log`. Its `close` is the agent spec's `on_end`. |
| `OutputStore` | `tools/results.py` | Saves clipped `bash` output in full; `read_output(handle)` pages it back. |
| Web tools | `tools/web.py` | `fetch_url` (http(s) only, public addresses unless `allow_private_fetch`, checked on every redirect hop) and `web_search` (SearXNG, only when `searxng_url` is set). |
| Retention | `runtime/retention.py` | `sweep` removes expired, then oldest, per-agent directories; `expire_files` removes old display logs; the backend runs both hourly. |
| `DisplayManager` | `cua/display.py` | One lazily started `Xvfb :N` (1280x800, N in 100..999) per agent, keyed by agent id and remembering its session; apps launched with an explicit `DISPLAY`. An agent's display stops when its run ends (main's when its session is deleted); `stop_session` stops a session's displays. |
| `FrameStore` | `cua/frames.py` | Stores screen captures as PNG frames per agent and publishes `screen.frame` with the agent's id. |
| Screen tools | `cua/tools.py`, `cua/screen.py` | Each agent has its own screen: a window one agent opened is never on another's, and parallel workers cannot click into each other's apps. Every role gets `screen_capture`, `screen_windows`, `screen_launch` and XTEST input (click, type, key, scroll); the input and launch tools are approval-gated in `ask` mode for every role, sandboxed or not, because input reaches apps outside the sandbox. `screen_launch` of a sandboxed role runs the app inside that agent's bwrap sandbox (see [Sandbox](#sandbox)); main and the Task Executor launch on the host. Xvfb has no window manager, so before listing windows or capturing, `fit_windows` moves (and if needed shrinks) any top-level window that sticks out past the screen edge. `screen_close(window_id)` sends `WM_DELETE_WINDOW` when the app supports it and otherwise disconnects the app's X client; it is not approval-gated (it only reaches the agent's own screen). Captures are at most 1280 px wide and every full-screen capture is stored as a frame. `screen_capture(window_id)` or `screen_capture(x, y, width, height)` crops a window or region and zooms it by a whole factor (up to 4x, within 1280x800) so small details get more image tokens; the text gives the offset and zoom for mapping clicks back. |

### Sandbox

Every role except the main agent and the Task Executor is sandboxed. A sandboxed
agent sees the session directory, but its writes land in
`<data>/sandboxes/<agent_run_id>/upper`:

- File tools read through `upper` onto the session directory and write only
  to `upper`. Deletions are overlay whiteouts.
- `bash` runs under `bwrap` with `/` bound read-only, a private `/tmp`, and an
  overlay of the session directory (`--overlay-src <workdir> --overlay <upper>
  <work> <workdir>`). The real `$HOME` and the rest of the filesystem are
  read-only; `HOME` is `/tmp/home` inside the private `/tmp`, with
  `XDG_CACHE_HOME`, `XDG_CONFIG_HOME` and `XDG_DATA_HOME` under it, so tools
  that write to their home (browsers, npm, pip caches) work.
- `screen_launch` runs the app under the same `bwrap` command (same overlay
  view, read-only `/`, private `/tmp`), with `DISPLAY` set to the session's
  Xvfb and only that display's socket (`/tmp/.X11-unix/X<N>`) bound in
  read-only, so the app still draws on the virtual screen but cannot write
  the user's files or run host commands. The result carries a `sandbox`
  note that the app sees the agent's sandbox view.
- Successful sandboxed `write`, `edit` and `bash` results carry a `sandbox`
  note: the user's files did not change.
- Sandboxed agents never need approval.

At startup `probe_sandbox` runs one command over a throwaway overlay. If
`bwrap` is missing or the overlay does not isolate writes, the reason is kept
in `Runtime.sandbox_unavailable` and sandboxed roles cannot be built
(`RoleError`). There is no copy fallback, so without a working sandbox no
worker can start.

### Agent environment

`bash` and `screen_launch` commands (host or sandboxed) do not inherit the
server's environment. `agent_env` (`tools/shell.py`) keeps only `PATH` (minus
the server's own virtualenv), `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`,
`LANGUAGE`, `LC_*`, `TZ`, the proxy variables and `SSL_CERT_FILE`/`SSL_CERT_DIR`;
API keys, tokens and the user's session variables are dropped. `bash` adds
`TERM=dumb`, `screen_launch` adds the session's `DISPLAY`, and the managed
Python adds its variables (below).

### Agent processes

`process_start` runs a command detached in its own process group and returns
at once (with `wait_port`, after up to 30 s for that local port to accept).
A sandboxed agent's process runs in its own long-lived `bwrap` over the
agent's overlay, so it sees the same files as the agent's `bash` calls and
keeps running between them; it shares the host network, so `curl
localhost:PORT` reaches it. `process_start` is approval-gated like `bash`.

Every agent command (`bash`, `process_start`) carries `TINYCUA_AGENT=<agent
id>` in its environment. When the agent's run ends (done, failed or
cancelled), `AgentHost.finish` awaits the spec's `on_end` hook,
`AgentProcesses.close`: it kills each started process group, then every
process whose environment still carries the agent's tag, so servers a `bash`
call detached with `nohup` or `setsid` die too. `Runtime.close` runs the
hooks of agents still running (`AgentHost.end_all`).

### Agent Python

Agent commands run on TinyCUA's own CPython, not the system one.
`Runtime.open` starts a background `ManagedPython.install`
(`tools/python.py`): `uv python install 3.12 --no-bin` into
`<data>/python/install` (a no-op when already installed), `uv python find`
for its path, then symlinks `python`, `python3`, `pip`, `pip3` and `uv` into
`<data>/python/bin`. 3.12 is chosen for wide binary-wheel coverage.

`bash` and `screen_launch` commands (host or sandboxed) wait up to 60 s for
the install, then run with `<data>/python/bin` first on `PATH`, the server's
own `VIRTUAL_ENV` (and its `bin`) removed, and `UV_PYTHON=<data>/python/bin/python3`,
`UV_PYTHON_DOWNLOADS=never`, `UV_LINK_MODE=copy`, `PIP_REQUIRE_VIRTUALENV=1`
and `PYTHONNOUSERSITE=1`. `UV_CACHE_DIR` is `<data>/python/cache` on the host
and `/tmp/tinycua-cache/uv` (the private tmpfs) in the sandbox, where the
data directory is read-only. So `python3 -m venv` and `uv venv`
build on the managed interpreter, and a bare `pip install` is refused. The
`bash` tool description tells agents to install packages in a venv.

If `uv` is not on `PATH` or the install fails, a WARNING is logged,
`Runtime.python.status` is `unavailable: <reason>`, and commands run on the
system Python from the allowlisted `PATH`.

### Agent browser

`Runtime.open` also starts `ManagedBrowser.install` (`tools/browser.py`): when
no `<data>/browser/chromium-*/chrome-linux64/chrome` exists yet, `uv tool run
playwright install chromium --no-shell` downloads Playwright's Chromium there
(about 400 MB, once). It then writes `chromium`, `chromium-browser`,
`google-chrome` and `chrome` shell shims into `<data>/python/bin`, which agent
commands already have first on `PATH`, so these names mean TinyCUA's browser
in `bash`, `process_start` and `screen_launch`. Snap browsers cannot start
inside bubblewrap; this one can. Sandboxed commands carry
`TINYCUA_SANDBOXED=1`, and the shim then adds `--no-sandbox` (bubblewrap is
the sandbox; Chrome's own cannot nest in it). Its profile lives under the
sandbox's private `HOME`. The `bash` description tells agents how to take a
headless screenshot and read it.

Commands do not wait for the browser download. If it fails or `uv` is
missing, a WARNING is logged, `Runtime.browser.status` is
`unavailable: <reason>`, and the names resolve to whatever the system has.

### Real writes and the change log

The Task Executor writes the real session directory. Its file tools record each
write through `Workspace.on_change`; its `bash` snapshots the tree before and
after the command and records every changed file (`files_changed` in the
result). Snapshots skip `.git`, `node_modules`, `.venv`, `__pycache__`,
files over 2 MB, and stop after 5,000 files. A revert restores the "before"
blob only if the file still matches the "after" blob; otherwise it is a
conflict ("revert newer changes first").

### Approvals

In an `ask` session, a non-sandboxed agent's call to `bash`, `write`, `edit`,
`screen_launch`, `screen_click`, `screen_type`, `screen_key` or
`screen_scroll` becomes a pending approval: an `approvals` row, an
`approval.requested` event, and agent status `awaiting_approval`. Approved
calls run; denied calls return
`{"error": "denied by the user; do not retry this call unless asked"}`.
Cancelling the waiting agent denies the request. `yolo` sessions are not
gated. The mode is read on every call, so switching it applies immediately.

### ask_user questions

A planning agent (main, Information Digester, Task Analyzer, Task Assessor)
asks the user with `ask_user(questions)`: 1 to 4 questions, each with non-blank
text (at most 500 characters), 2 to 4 options with unique labels (at most 80
characters, optional description at most 200) and `multi_select` (default
`false`). A question is not a separate record: it is the `ask_user` tool call
itself, identified by its tool call id. The call's arguments are the questions
and its tool result is the answer, both in `messages`; nothing else is stored.

The role's `before_tool` tries `Questions.intercept` first, then the approval
guard (`ask_user` is never gated). For a valid call it keeps the call in
memory, publishes `question.asked`, sets the agent's status to the existing
`pending` and waits. An invalid call returns `error: <reason>` and nothing is
kept. `pending` therefore has two meanings: an agent not started yet, or an
agent waiting on a question; the pending-questions list tells them apart.

The user ends the call from the card in one of two ways (each text is at most 4,000
characters):

- **Answers**: one per question. A single-select question takes one option or
  the user's own answer; a multi-select question takes one or more distinct
  options, an own answer, or both. Each chosen option may carry its own note.
  The result is `Q<n>: <question>` / `A: <label> (note: <note>), <label>, own
  answer: <text>` (`A: <text>` for an own answer alone).
- **Decline** (Skip): the result says the user declined and tells the agent to
  go on with its best judgment and not ask again. The run is not stopped.

An answer that does not fit is refused and the call stays pending. The result
is that of the one call, so it reaches only the asking agent: no relay through
main or a parent, and main gets no turn for a subagent's question. The agent's
status returns to `running`. A chat message sent while main waits on its own
question is one chat reply to the whole call, with the result `The user
answered in chat instead of choosing options:` and the message. The web UI hides
its chat box meanwhile, so this covers other API clients. It is checked before
the session lock is taken, because main's waiting turn holds the lock, and no
new main turn starts.
There is no timeout and no automatic answer.

Cancelling the asking agent (directly, through its worker, or by a rewind)
ends the call and publishes `question.answered` with `cancelled`. Pending
calls live only in memory: after a restart none is pending, and the waiting
agent, being `pending`, is marked `interrupted` like other agents left active.

There is one approval mode for the whole server. It is stored as the
`default_approval_mode` setting and copied to `sessions.approval_mode` of every
session: at server start, when the setting is saved, and when a session is
created or patched with a mode. Switching it in one session switches all of
them, including sessions with running agents.

### Compaction (VCC style)

Before each LLM call, `Compactor.view` checks the estimated size (about four
characters per token, 800 per image) against the model profile's
`max_context`. Above 60%, older messages are replaced by one summary and
roughly the newest 30% stay verbatim. The summary has these sections when
non-empty: Pinned context, Goal (the first compacted user message), Files,
Outstanding (errors), Recent requests, Status, Notes, and a `#N` one-line
transcript. It is stored in `compactions`; compaction never deletes raw messages (only a
[rewind](#rewind) or a session delete does).
Agents read them back with `recall` (query, `ref`, range, note or tag), keep
standing context with `pin` (agent pins and session pins both appear), and
label ranges with `mark`.

## Data flow of one user message

1. **Interrupt.** `POST /api/sessions/{id}/messages` calls
   `Conductor.send`. Under the session lock, `SessionControl.interrupt_session`
   pauses every live, running, unheld non-main agent (Information Digesters and their
   subagents). Each pauses at its next checkpoint, so an in-flight tool call
   finishes first.
2. **Main turn.** The main agent (created on first use) starts with its
   stored history plus the user message. Its system prompt ends with
   `Working folder: <session workdir>` (main gives workers paths relative to
   it) and a `Workers:` list (id, status, held, title). It answers directly with its
   read-only tools or calls `start_worker(goals)`, `steer_worker`,
   `pause_worker`, `resume_worker`, `cancel_worker`.
3. **Worker.** `start_worker` creates an `information_digester` row whose `worker_id` is
   its own id, stores goal version 1 (summary: the goal's first sentence), and starts the Information Digester with the goal.
   One worker starts per goal (at most `max_parallel_llm` active workers of
   main). A successful call ends main's turn right after the tool (SDK
   `StopRun`), with the generated reply "Started N worker(s): ... I'll
   report back when they finish."; invalid goals or a full cap return an
   error and the turn continues.
4. **Subagents.** The Information Digester calls `find_facts` (one FactFinder per
   question, run concurrently and gated by `LLMGate`), `draft_tasks` (a
   plan chain) and `execute_task` (an execution chain); see
   [Delegation chains](#delegation-chains). Each subagent's first message is
   the worker's current goal plus its brief: the full goal for the Task
   Analyzer and Task Assessor, only the goal summary for every other role
   (Fact Finder, Task Executor, Result Reviewer). A FactFinder's last message is
   returned to the Information Digester with `files changed: ...` appended (sandbox
   upper-layer files for sandboxed roles, `file_changes` rows for the
   Task Executor); a chain returns one short summary.
5. **Auto-resume.** When the main turn ends, the reply is returned to the
   caller and every agent paused in step 1 resumes unless it was held in the
   meantime (by `pause_worker` or a UI/API pause).
6. **Report turn.** When the Information Digester's loop ends, its last message is
   published as `worker.finished` (`done`, `cancelled`, or `failed` for any
   other end state). The Conductor then runs a main turn whose input is
   `[worker <id> finished: <status>]` plus that message, so the main agent
   can tell the user or ask the user a question the worker ended with. A
   worker cancelled by main's own `cancel_worker` (or by a session delete)
   gets no report turn; one cancelled through the API/UI does, if it was
   running in this process, with the input `[worker <id> cancelled by the
   user]` plus "Do not resume or restart it. Tell the user it was stopped."
7. **Cancel.** A user cancel is final. An API/UI `cancel` of an Information
   Digester marks the worker cancelled by the user (`agent_runs.error` =
   `cancelled by the user`, so it survives a restart; `list_workers` shows
   `[cancelled, by the user]`). In a main turn not started by a user
   message (a report turn), `resume_worker` on it returns `error: worker
   <id> was cancelled by the user; do not resume or restart it unless the
   user asks`, and in the report turn announcing the cancel `start_worker`
   refuses too (nothing starts). A main turn started by a later user
   message may resume it; continuing it clears the mark. Main's own
   `cancel_worker` sets no mark.
   Cancelling a worker (main's `cancel_worker`, or API `cancel`
   on an Information Digester) cancels the Information Digester first, so it cannot react or start new
   subagents, then every subagent of it that has not ended, live or stored,
   and waits for them. A stored worker gets its `worker.finished` event at
   that point. Nothing of the worker is left running, paused or
   `interrupted`.
8. **Answer.** The user's answer reaches the worker through main's
   `resume_worker(worker_id, message)`, which continues an ended Information Digester with
   the message in its own transcript.

Agents in a worker only see the goal (full or summary, by role) and their brief. Supervisors get more
detail through the supervision tools rather than through forced reports.

## Rewind

`POST /api/sessions/{id}/rewind` with `{seq, text}` calls `Conductor.rewind`,
then sends `text` as a new user message. `seq` must be a message the user
sent to the main agent (a worker report is refused). The rewind point is the
time that message was stored.

1. **Stop.** The main turn is cancelled. Every agent main started at or after
   the rewind point is cancelled with its whole tree. Workers started before
   it, and anything they start later, are kept and keep running.
2. **Restore files.** The unreverted `file_changes` rows that main and the
   removed agents made since the rewind point are reverted, newest first. All
   affected files are checked first: if one no longer matches its last
   recorded content, the rewind fails with `409 rewind_refused`: the agents
   stay stopped, but no file is touched and nothing is deleted.
3. **Forget.** This is the one place stored history is deleted without
   deleting the session, and it cannot be undone:
   - main's `messages` from `seq` on, and its `compactions` and `notes` that
     reach `seq` or later;
   - main's `events` and `approvals` since the rewind point;
   - for each removed agent: its `agent_runs` row, `events`, `approvals`,
     `worker_goals`, `tasks` and `facts`; its messages, compactions and notes
     go with the row (`ON DELETE CASCADE`).
4. **Publish.** A `session.rewound` event with `{seq}` tells clients to
   reload the session.

The deletes are separate statements, not one transaction. The rewind and the
send that follows are also separate steps: if the send fails, the session
stays rewound.

## Delegation chains

The Information Digester never decides "iterate again": it gets an approved
result or a replan proposal. Every round runs in a **fresh** agent (new
context); every chain agent ends with a verdict or handoff tool (see Governance
below), and the worker
code (`Workers` in `runtime/worker.py`) spawns the next agents, counts rounds
and enforces the caps. Agents cannot spawn agents or exceed a cap.

**Plan chain** (`draft_tasks(brief)`): Task Analyzer (child of the Information Digester) ->
Task Assessor (child of that analyzer). The analyzer submits its plan with
`propose_tasks([{title, description}])`, which ends its run with the result
`Proposed N tasks: <title>; ...`. The assessor's brief has the request, the
proposal as numbered tasks (`1. <title>` then its description) and that
"Analyzer summary". The assessor ends with `approve_plan(review)` or
`revise_plan(feedback)`. On `revise_plan`, a fresh Task Analyzer (child of
that assessor; brief: original brief, previous numbered tasks, feedback; it
must call `propose_tasks` again) and a fresh Task Assessor (child of that
analyzer) run. At most 3 revision rounds; after that `revise_plan` refuses
and the assessor must call `approve_plan`.

Approved (`approve_plan`): the runner creates the proposed tasks through
`WorkStore` (top-level, in order, title and full description) and returns
`PLAN approved (rounds: N); created tasks #a, #b`, one `#id title` line per
task, the final review, the agent ids and "Run them with
execute_task(task_id)." There is no "reviewed but not approved" outcome: a
plan is approved or the chain fails. A chain agent that failed twice
(including an assessor that gave no verdict): `PLAN error: <role> <id> failed
twice (<reason>); the plan was NOT reviewed and no tasks were created. Call
draft_tasks again or report the failure.` plus the agent ids; the proposal
is not shown and there is no `create_tasks` hint.

**Execution chain** (`execute_task(task_id, notes="")`): the task is set
`in_progress`; Task Executor (child of the Information Digester) -> Result Reviewer (child of
that executor). Every brief of the chain uses the stored task:
`Task #N <title>`, its description and, when `notes` is given,
"Notes from the Information Digester:" plus the notes.

- `approve_result(review)`: **APPROVED**. The task is
  set `done` (result: the executor's last message). The Information Digester gets the final
  executor message, the files changed by all executors of the chain, the
  final review, the fix-round count and the agent ids.
- `request_fix(findings)`: a fresh Task Executor (child of that reviewer;
  brief: stored task and notes, findings, previous executor message with its
  files changed) and a fresh Result Reviewer (child of it). At most
  `max_fix_rounds` fix rounds (setting, default 3, so 4 executions; `0` = no
  limit); after that `request_fix` refuses and the reviewer must call
  `approve_result` or `request_replan`. Plan revisions keep their own fixed
  limit of 3.
- `request_replan(reason)` (reviewer) or `declare_blocker(reason)`
  (executor; no reviewer runs): a fresh Task Analyzer (child of the
  requesting agent) gets the stored task and notes, last executor message,
  all reviews and the reason, and a plan chain runs on it. If the replan is
  approved, its tasks are created as children of the failed task (status
  `pending`); otherwise nothing is created. The task is set `failed`
  (result: the reason) and the Information Digester gets **REPLAN**: the
  failure point (agent id and reason), the last review, the fix-round count,
  the replan outcome (`approved (rounds: N); created tasks #a, #b (subtasks
  of #N)` with `#id title` lines, or `error: <role> <id> failed
  twice (...); the plan was NOT reviewed and no tasks were created` without
  the proposal and with a hint never to create tasks from it), the
  assessor's final word and the agent ids. It may skip rejected child tasks with `update_task`. There is
  one replan per `execute_task` call: the replan's plan chain returns to the
  Information Digester.
- A chain agent that fails twice (see below) stops the chain: the
  Information Digester gets `NOT REVIEWED task #N: <role> <id> failed twice
  (<reason>); the task stays in progress. Call execute_task again or report
  the failure.` plus the agent ids, and the task stays `in_progress`
  (never `done`).

**Failure is never approval.** A chain agent fails when it ends without a
verdict or handoff and not `done` (model error, `max_iterations` or another
safety stop, cancellation), or when a Task Analyzer, Task Assessor or Result
Reviewer finishes without its tool even after its one reminder. The reminder
is one follow-up user message on the same run: "You did not submit the
plan. Call propose_tasks with the tasks now." (analyzer), "You did not give
a verdict. Call approve_plan(review) or revise_plan(feedback)." (assessor),
"You did not give a verdict. Call approve_result(review),
request_fix(findings) or request_replan(reason)." (reviewer). The runner
then starts **one** fresh
replacement of the same role with the same brief and the same parent; it is
not a revision or fix round and its row title is `replaces <id>`. If the
replacement succeeds the chain goes on normally. If it fails too, the chain
ends unreviewed as described above: no tasks are created and an executed
task stays `in_progress`. The Information Digester's prompt says a failed or
unreviewed plan or result is never approved and tasks are never created
from an unreviewed proposal.

**Governance.**

| Role | Verdict and handoff tools (only inside a chain) |
|---|---|
| `task_analyzer` | `propose_tasks(tasks)` (plan chains) |
| `task_assessor` | `approve_plan(review)`, `revise_plan(feedback)` |
| `result_reviewer` | `approve_result(review)`, `request_fix(findings)`, `request_replan(reason)` |
| `task_executor` | `declare_blocker(reason)` (finishing normally = ready for review) |

- `spec_for` adds these tools only while the agent runs inside a chain
  (the chain context is kept in memory for that run). Other roles, agents
  outside chains, and a chain agent rebuilt later (for example by
  `ask_agent`) have none.
- **Terminating:** a valid call records the verdict and returns the SDK's
  `StopRun(text, result=..., append=False)`; the tools are built with
  `can_end_run=True`. The run ends right after the tool, with no further LLM
  turn: status `done`, result the tool's text (review, feedback, findings,
  reason, or the plan summary), which the chain runner passes on. The text
  is not repeated: the tool result is a short confirmation (`Verdict
  recorded: plan approved.` / `revision requested.` / `result approved.` /
  `fix requested.` / `replan requested.`, `Blocker recorded.`, `Plan
  recorded (N tasks).`) and no assistant message follows it, so the
  history ends with the tool result. Tool calls after it
  in the same model turn are not run (each gets `error: not run: ...`).
- Invalid calls return `error: ...` and the run goes on: blank text, an
  invalid plan, or a capped `revise_plan`/`request_fix` (the error names the
  tools still allowed). The approval guard still applies to chain agents.
- No forced retries beyond the one reminder and the one replacement of a
  failed agent. Approval is explicit: only `approve_plan` and
  `approve_result` approve.

**Inspection.** Every agent of an `execute_task` chain (including its replan
plan chain) has `agent_runs.task_id`; `draft_tasks` agents have none. The
Information Digester's `task_trace(task_id)` lists that task's chain agents, one line each,
indented by depth: `role [status] round N: first result line (id)` (round:
how many ancestors of the same role it has; the first line is cut to 100
characters; a replacement shows `(id, replaces <id>)`), and points to
`read_transcript` for details. It only covers
tasks of the caller's own worker (`error: no task #N` otherwise).

## Data model

SQLite (WAL, foreign keys on) at `<data>/tinycua.db`. Migrations are the
numbered files in `tinycua/store/schema/` applied at startup through
`PRAGMA user_version`; opening a database from a newer schema fails.
`003_role_names.sql` renames the early beta role names (`digester`,
`drafter`, `assessor`, `executor`, `reviewer`) in `agent_runs.role` to the
current ones; agent ids keep their old prefix. `004_agent_task.sql` adds the
nullable `agent_runs.task_id`. `005_goal_summary.sql` adds
`worker_goals.summary` (`''` on older goals, read as their first sentence).

| Table | Key columns | Notes |
|---|---|---|
| `settings` | `key`, `value_json` | `max_parallel_llm`, `searxng_url`, `allow_private_fetch`, `retention_days`, `retention_max_gb`, `max_iterations` (LLM turns per agent start, default `0` = no limit; the `no_progress` stop still applies), `max_fix_rounds` (review fix rounds per task, default `3`, `0` = no limit), `default_approval_mode` (`ask`/`yolo`, default `ask`; the one mode every session uses). |
| `model_profiles` | `id`, `name`, `base_url`, `api_key`, `model`, `supports_vision`, `max_context` | OpenAI-compatible endpoints. The API key is stored in this table and never returned by the API. |
| `sessions` | `id`, `title`, `workdir`, `model_profile_id`, `approval_mode` (`ask`/`yolo`) | `approval_mode` always equals the `default_approval_mode` setting. Deleting a session cascades to its agents, messages, events, changes and approvals; the workdir is kept. |
| `agent_runs` | `id` (`<role>-<8 hex>`), `session_id`, `parent_id`, `worker_id`, `role`, `status`, `hold`, `title`, `brief`, `result`, `error`, `sandbox_dir`, `task_id`, `ended_at` | `task_id` is the task of the `execute_task` chain the agent ran in (`NULL` otherwise). Status: `pending` (not started, or waiting on an `ask_user` question), `running`, `paused`, `awaiting_approval`, `done`, `failed`, `cancelled`, `interrupted`. `result` is the agent's last message. `sandbox_dir` is set for sandboxed agents (`<data>/sandboxes/<id>/upper`, where their writes go) and `NULL` for agents that write the session directory (main, task_executor). |
| `messages` | `agent_run_id`, `seq`, `role`, `content_json`, `text` | Full LLM-bound history per agent, unique per `(agent_run_id, seq)`. |
| `messages_fts` | `text` | FTS5 index kept in sync by triggers; used by `recall` and `search_transcripts`. |
| `events` | `seq`, `session_id`, `agent_run_id`, `type`, `payload_json` | Append-only except for a rewind, which deletes the events it undoes; SSE replay source. |
| `compactions` | `agent_run_id`, `upto_seq`, `summary_json` | One row per compaction. |
| `pins` | `scope_id` (agent or session id), `key`, `text`, `source` (`agent`/`user`) | Standing context shown in every summary. |
| `notes` | `agent_run_id`, `tag`, `from_seq`, `to_seq`, `title`, `body`, `open` | Written by `mark`. |
| `file_changes` | `session_id`, `agent_run_id`, `path`, `before_sha`, `after_sha`, `diff`, `reverted_at` | Blobs live in `<data>/blobs/<sha[:2]>/<sha>`. |
| `approvals` | `id` (`apr-...`), `session_id`, `agent_run_id`, `tool_name`, `args_json`, `status` (`pending`/`approved`/`denied`) | |
| `worker_goals` | `worker_id`, `version`, `content`, `summary` | Free-text goal plus a 1–2 sentence summary (at most 200 characters); the latest version is current. |
| `tasks` | `id`, `worker_id`, `parent_id`, `title`, `description`, `status`, `result` | Status: `pending`, `in_progress`, `done`, `failed`, `skipped`. |
| `facts` | `worker_id`, `agent_run_id`, `statement`, `source` | Shared fact ledger of one worker. |

### Data directory

| Path | Content | Swept by retention |
|---|---|---|
| `tinycua.db` | The database above | no |
| `blobs/` | Change-log file versions | no |
| `workspaces/<session_id>/` | Default session directory when none is given | no |
| `sandboxes/<agent_run_id>/{upper,work}` | Sandbox overlays | yes |
| `outputs/<agent_run_id>/` | Full text of clipped `bash` output | yes |
| `frames/<session_id>/<agent_id>/<frame_id>.png` | Screen frames | yes |
| `displays/<session_id>.log` | Xvfb and launched-app logs | by age only |

The backend sweeps `sandboxes`, `outputs` and `frames` at startup and then
hourly: entries untouched for `retention_days` are removed, then the oldest
until the directory fits `retention_max_gb`. The size budget applies per
swept directory, so the three together may use up to three times
`retention_max_gb`. Directories of live agents and of sessions with a
running display are kept. Display logs (`displays/*.log`) untouched for
`retention_days` are deleted too, except those of sessions with a running
display; they have no size budget. `blobs/` and `workspaces/` are never
swept: they hold the change log's revert history and the user's work.

## Events

Every event is `{"seq", "session_id", "agent_run_id", "type", "payload",
"created_at"}`.

| Type | Payload | Source |
|---|---|---|
| `agent.created` | The full `agent_runs` row | `AgentHost.create` |
| `agent.status` | `{"status", "hold"}` (`hold` is a bool) | every status change |
| `llm.delta` | `{"kind": "content" \| "reasoning", "delta"}`; ephemeral, `seq` is `null` | model streaming |
| `llm.tool_delta` | `{"index", "id", "name", "delta"}`; ephemeral, `seq` is `null`. `index` counts tool calls within one LLM call (from 0); `id` is the call id that `tool.started` will carry (`null` if the provider sends none). The first event per call has `delta: ""`; later ones carry argument text, coalesced to at most one event per 100 ms or 200 characters and flushed when the arguments end | model streaming a tool call |
| `llm.usage` | `{"input_tokens", "output_tokens", "total_tokens"}` | after each LLM call |
| `tool.started` | `{"call": {"id", "name", "arguments"}}` | before a tool runs |
| `tool.finished` | `{"call": {...}, "result"}`; `result` is a string cut to 4,000 characters (non-string results are `repr`'d) | after a tool runs |
| `run.steered` | `{"content"}` | a steer message was added to the run |
| `approval.requested` | `{"id", "tool", "arguments"}` | gated call in an `ask` session |
| `approval.decided` | `{"id", "status"}` | decision, cancellation or restart |
| `question.asked` | `{"call_id", "questions": [{"question", "multi_select", "options": [{"label", "description"?}]}]}` | a valid `ask_user` call starts waiting |
| `question.answered` | `{"call_id", "status": "answered" \| "declined" \| "cancelled", "answers"?, "reply"?}`; `answers` is one `{"choices", "notes", "text"}` per question, `reply` a chat message that answered main's question | the user answered or declined, or the asking run was cancelled |
| `worker.finished` | `{"worker_id", "status": "done" \| "cancelled" \| "failed", "summary"}`; `summary` is the last message, the error, or the status | Information Digester loop ended, or a stored worker was cancelled |
| `screen.frame` | `{"frame_id", "width", "height"}`; `agent_run_id` is the agent whose screen it is | each stored capture |
| `session.rewound` | `{"seq"}`: the user message the session was rewound to; `agent_run_id` is `null` | `Conductor.rewind` |

## Restart recovery

`Runtime.open` recovers the state a previous process left:

- Agents in `pending`, `running` or `paused` become `interrupted` with
  `hold = 1`. Nothing restarts automatically.
- Pending approvals are denied (`approval.decided` with `denied`).
- No `ask_user` call is pending: they live only in memory, and their agents
  (`pending` while waiting) are marked `interrupted` above.
- The main agent simply starts again on the next user message, with its
  stored history.
- An interrupted worker is continued by the main agent's
  `resume_worker(worker_id, message?)` or an API/UI `resume` on the
  Information Digester (`Conductor.continue_worker`): there is no live run to release,
  so the Information Digester is started again with the message (default "Continue
  where you left off.") on top of its stored transcript, and its report
  turn follows when it ends. Its subagents left `interrupted` are first
  marked `cancelled` (their delegating tool call died with the old
  process); the Information Digester delegates again if it still needs the work.
- An API/UI `resume` on an interrupted subagent returns `409 conflict`: it
  cannot run on its own; resuming its worker delegates again. On an
  interrupted main agent it only clears the hold; main starts again on the
  next user message.
- Until then, stale workers are marked in main's `Workers:` block so it can
  ask the user to resume or cancel them.
- Virtual displays do not survive a restart; a new one starts on first use.
