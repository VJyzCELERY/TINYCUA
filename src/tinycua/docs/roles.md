# TinyCUA roles

Each role is a prompt file (`tinycua/roles/prompts/<role>.md`), a list of
tool kinds and a sandbox flag, defined in `tinycua/roles/registry.py`.
`build_spec` turns a role into an `AgentSpec`; callers append their own tools
(worker control, supervision, goal, facts, tasks, delegation). See
[architecture.md](architecture.md) for how the pieces fit together.

## Results: the last message

There is no report tool. An agent ends when it replies without calling
tools; that last message is its result (`agent_runs.result`). The report
formats in the prompts (for example `DONE`/`FAILED`/`NEEDS_INPUT`) are
guidance for the model, not enforced or parsed by the runtime. Inside
delegation chains every agent ends with a verdict or handoff tool (see
below), never by a verdict word: a valid call ends its run at once, with the
tool's text as its result; the tool result is only a short confirmation
(`Verdict recorded: ...`) and no assistant message repeats the text. Approval is explicit (`approve_plan`,
`approve_result`); finishing without a verdict is never approval. The only
runtime stops besides a normal end are the SDK safety stops (`no_progress`,
and `max_iterations`: LLM turns per start, the global `max_iterations`
setting, default `0` = no limit), which mark the agent `failed`. A
failed agent is never an approval: inside a chain it gets one fresh
replacement, and a second failure leaves the plan or task unreviewed (see
[architecture.md](architecture.md#failure-is-never-approval)).

When the Information Digester delegates to a FactFinder, and when a chain
passes a Task Executor's message on, the runtime appends the files changed:

- Sandboxed roles: `files changed (sandbox only): a, b` (plus `deleted: ...`),
  read from the sandbox upper layer.
- Task Executor: `files changed: a, b` from its recorded `file_changes` rows.
- `files changed: none` when nothing changed.

## Tool kinds

| Kind | Tools |
|---|---|
| `read_files` | `read`, `ls`, `grep`, `find` |
| `files` | `read`, `write`, `edit`, `ls`, `find`, `grep` (`write`/`edit` results include a unified diff) |
| `bash` | `bash` (sandboxed under bwrap, or real with change recording for the Task Executor) |
| `web` | `fetch_url`; `web_search` only when the `searxng_url` setting is set |
| `memory` | `recall`, `pin`, `mark` |
| `read_output` | `read_output` (pages through clipped `bash` output) |
| `process` | `process_start` (detached command, optional `wait_port`), `process_output`, `process_stop`, `process_list`; at most 4 running per agent, all stopped when the agent's run ends |
| `screen` | `screen_capture`, `screen_windows`, `screen_launch`, `screen_click`, `screen_type`, `screen_key`, `screen_scroll`, `screen_close` (each agent has its own screen) |
| `ask_user` | `ask_user(questions)`: 1 to 4 questions, each with 2 to 4 options and an optional `multi_select`; the user's answer, chat reply or refusal to answer is the tool result. Planning roles only |

## Role table

| Role | Sandboxed | Built-in tool kinds | Extra tools |
|---|---|---|---|
| `main` | no (no file write tools) | `read_files`, `web`, `memory`, `screen`, `ask_user` | worker control, supervision (scope: its workers) |
| `information_digester` | yes | `files`, `bash`, `process`, `web`, `memory`, `read_output`, `screen`, `ask_user` | goal, facts, tasks, supervision (scope: whole session), delegation |
| `fact_finder` | yes | same as information_digester, without `ask_user` | `record_fact`, `list_facts` |
| `task_analyzer` | yes | same as information_digester (with `ask_user`) | `record_fact`, `list_facts`; in a plan chain `propose_tasks` |
| `task_assessor` | yes | same as information_digester (with `ask_user`) | `record_fact`, `list_facts`; in a chain `approve_plan`, `revise_plan` |
| `task_executor` | no (real writes) | `files`, `bash`, `process`, `web`, `memory`, `read_output`, `screen` | `record_fact`, `list_facts`; in a chain `declare_blocker` |
| `result_reviewer` | yes | same as information_digester, without `ask_user` | `record_fact`, `list_facts`; in a chain `approve_result`, `request_fix`, `request_replan` |

Every role gets full read access. Sandboxed roles may write, but only to
their private overlay (`<data>/sandboxes/<agent_run_id>/upper`), so their file
and shell tools never need approval. A sandboxed role's `screen_launch`
runs the app inside its own bwrap sandbox (same overlay view as its file
tools, private `/tmp`, only the session's X socket bound in), so the app
sees the agent's sandbox view and cannot change the user's files; main and
the Task Executor launch apps on the host. Screen input (click, type, key,
scroll) reaches apps outside the sandbox, so in `ask` sessions `screen_launch` and
the input tools need approval for every role. The Task Executor's `bash`, `write` and `edit` also
need approval in `ask` sessions.

Only the planning roles (main, Information Digester, Task Analyzer, Task
Assessor) can ask the user with `ask_user`, in every session mode and in every
chain they run in, replan chains included. Execution roles (Fact Finder, Task
Executor, Result Reviewer) never get it, so execution stays autonomous. The
answer goes only to the agent that asked; see
[architecture.md](architecture.md#ask_user-questions).

## Roles

### main

The conversational entry point, one per session, persistent across turns.
It uses the LLM gate's priority lane.

- **Purpose:** answer directly when read-only tools suffice; start a worker
  when files must change, commands must run, or the work has many steps;
  relay worker results and questions to the user.
- **Worker tools** (`runtime/conductor.py`): `start_worker(goals)` (one
  goal per independent worker; a plain string is one goal),
  `list_workers()`, `pause_worker(worker_id)` (hold),
  `resume_worker(worker_id, message?)` (release a held worker, continue
  one a restart left `interrupted` (default message "Continue where you
  left off."), or continue an ended one with a message),
  `steer_worker(worker_id, message)` (queue instructions for a running
  worker), `cancel_worker(worker_id)` (the worker and every subagent of it
  that has not ended, running or not, also after a restart). They act on
  workers this main agent started and, except `cancel_worker`, on any agent
  working for one of them (its `worker_id`): `steer_worker(<agent id>, ...)`
  queues the message straight into that agent's run (read at its next step,
  or when it resumes if paused), `pause_worker` holds it, `resume_worker`
  releases a held one (an ended chain agent cannot be resumed; the result
  names its worker). `cancel_worker` on a chain agent is refused and names
  the worker to cancel. Steering a worker that is waiting for chain agents
  says so and names them, so main does not claim the message reached them.
- **Guards:** a successful `start_worker` starts every goal and ends main's
  turn right after the tool (no further LLM turn; later calls of that model
  turn are not run). The reply shown to the user is generated: `Started N
  worker(s):` with one numbered goal first line each (cut to 80 characters)
  and "I'll report back when they finish."; the tool result holds the worker
  ids. So main starts workers at most once per turn. All goals are checked
  before any starts; an error starts nothing and the turn goes on: a blank
  goal, two equal goals, a goal one of main's active workers already has
  (whitespace and case ignored), or more workers than the cap. The cap is
  the `max_parallel_llm` setting (the LLM gate's limit): main's active
  (not ended) workers plus the new goals may not exceed it (with no active
  worker the error tells main to put the parts of one request into one goal
  that keeps every requirement), and the tool's
  description states it ("Start up to N worker(s) at once"). `resume_worker` refuses a worker that is
  running and not held (use `steer_worker`); an interrupt-paused worker
  during main's turn can still be resumed.
- **Context:** its system prompt ends with `Working folder: <session
  workdir>` and a `Workers:` list (id, status, held, title), rebuilt every
  turn; `list_workers` returns the `Workers:` text. The prompt tells main
  to give workers paths relative to the working folder and never invent
  locations such as `/workspace`.
  A worker that is not running in this process but has not ended (for
  example `interrupted` by a restart) is marked `stale`; an ended worker
  with subagents that have not ended is marked `dangling subagents`. When
  any is marked, a last line asks main to ask the user and then
  `resume_worker` or `cancel_worker`. Nothing is cleaned up automatically.
- **Last message:** the chat reply. After a worker ends (except when main
  cancelled it itself), main gets a report turn with `[worker <id> finished: <status>]` and the Information Digester's last
  message; its reply should state the result in plain words or ask the
  user the worker's question. A worker the user cancelled (API/UI) is
  reported as `[worker <id> cancelled by the user]` plus "Do not resume or
  restart it. Tell the user it was stopped."; it stays cancelled unless the
  user asks again (see architecture.md, Cancel).

### information_digester (Information Digester)

The worker itself: one Information Digester per worker; its `worker_id` is its own id.
It plans and delegates, and is re-entered after every delegation (it is the
worker's loop). It does not judge review rounds: chains return an approved
result or a replan proposal.

- **Goal tools:** `set_goal(content, summary)`, `update_goal(content,
  summary)`. `summary` is one or two sentences (what the user wants, no
  acceptance details), non-blank and at most 200 characters; otherwise the
  tool returns `error: ...`. Each write is a new version. Goal v1 from
  `start_worker` uses the request's first sentence (up to `. ` or a newline)
  as its summary until the Digester sets one.
- **Who sees what:** every subagent's first message starts with the latest
  goal. The Information Digester, Task Analyzer and Task Assessor (including
  replan chains) get the full goal under `Goal:`; every other role (Fact
  Finder, Task Executor, Result Reviewer) gets only the summary under
  `Goal (summary; your task below is what you do):`, so plan-level
  acceptance checks do not pull it outside its own task.
- **Facts:** `record_fact(statement, source?)`, `list_facts()`, shared by
  every agent of the worker.
- **Tasks:** `create_tasks(tasks, parent_id?)` (manual tasks; items
  `{title, description}` with a full description, plain title strings still
  accepted), `list_tasks()`, `update_task(task_id, status?, result?)`.
- **Delegation** (`runtime/worker.py`):
  - `find_facts(questions)`: one FactFinder per question, run concurrently;
    answers come back together, each prefixed with the agent id.
  - `draft_tasks(brief)`: a plan chain (Task Analyzer -> Task Assessor,
    fresh pairs on `revise_plan`, at most 3 rounds). When the assessor calls
    `approve_plan`, the proposed tasks are created (top-level, in order,
    title and full description) and the result is `PLAN approved (rounds:
    N); created tasks #a, #b`, one `#id title` line per task, the final
    review, the agent ids and "Run them with execute_task(task_id)."
    A chain agent that failed twice (including an assessor that gave no
    verdict, also at the cap): `PLAN error: ... the plan was NOT
    reviewed and no tasks were created. Call draft_tasks again or report
    the failure.`, without the proposal or a `create_tasks` hint.
    The first Task Analyzer's message is `Goal:`, then `Request:` (the
    brief, as information), then `Your task:` "Draft a task plan for the
    goal and request above and submit it with propose_tasks. Do not create
    or change files."
  - `execute_task(task_id, notes="")`: marks the task `in_progress` and
    runs an execution chain (Task Executor -> Result Reviewer, fresh pairs on
    `request_fix`, at most 3 fix rounds; `request_replan` or
    `declare_blocker` runs a plan chain on the failed task). The Executor's
    brief is built from the stored task (`Task #N <title>`, its description,
    then the optional notes under "Notes from the Information Digester:").
    Returns `APPROVED ...` (task set `done`), `REPLAN ...` (task set
    `failed`; an approved replan's tasks are already created as its
    children, and the Information Digester skips any it rejects with
    `update_task`) or, when a chain agent failed twice, `NOT REVIEWED task
    #N: ...` (task stays `in_progress`).
  - `task_trace(task_id)`: one line per agent of that task's chain,
    indented by depth (role, status, round, first result line, id); use
    `read_transcript` for details. Only the worker's own tasks.
  - See [architecture.md](architecture.md#delegation-chains) for the chain
    rules (parents, briefs, caps, verdicts).
- **Supervision:** all four tools, over every agent in the session (main
  included).
- **Last message:** the worker report, published as `worker.finished` and
  passed to main. Prompt guidance: first line `DONE`, `FAILED` or
  `NEEDS_INPUT`; what changed and how it was checked; for `NEEDS_INPUT`, one
  question for the user.

The Information Digester's own `write`, `edit` and `bash` only touch its sandbox. Real
changes happen only through `execute_task`.

### fact_finder (Fact Finder)

- **Purpose:** answer one question with facts, using files, commands and the
  web.
- **Last message (guidance):** each fact with its source (path, command or
  URL), and what could not be found. Facts should also be saved with
  `record_fact` as they are found.

### task_analyzer (Task Analyzer)

- **Purpose:** write a task plan for the goal; it does not do the tasks.
  In a revision it gets the previous numbered tasks and the assessor's
  feedback; in a replan the failed task, the last executor message, the
  reviews and the reason. It must not add limits the user did not ask for
  (for example word counts).
- **Plan submission:** inside a plan chain it submits the plan with
  `propose_tasks(tasks)`: items `{title, description}`, the description
  holding what to do (exact paths) and how to check it is done. A valid call
  ends its run; its result is `Proposed N tasks: <title>; <title>`, shown
  to the assessor as "Analyzer summary". Invalid input (empty list, blank
  title or description, a description over 1500 characters, or a fenced
  code block over 10 lines) returns `error: ...` and the run goes on; the
  limits keep the analyzer from writing the deliverable into the plan.
  An analyzer that finishes without a plan gets one reminder; still none is
  a failed analyzer: one fresh replacement analyzer runs before the chain
  errors.

### task_assessor (Task Assessor)

- **Purpose:** review the Task Analyzer's plan (numbered tasks with title and
  description, plus the analyzer's summary, given in its brief) against the
  goal: every goal requirement covered by a task, every task with a
  concrete check, no wrong formulas or assumptions.
- **Verdict:** exactly one of `approve_plan(review)` or
  `revise_plan(feedback)` (a fresh Task Analyzer revises); either ends its
  run. Finishing without a verdict gets one reminder ("You did not give a
  verdict. Call approve_plan(review) or revise_plan(feedback).") and then
  counts as a failed assessor. At the cap `revise_plan` refuses with an
  error naming `approve_plan` and the run goes on.

### task_executor (Task Executor)

- **Purpose:** do one task in the real session directory; the only role
  whose writes, commands and GUI actions are real. It also explores. Its
  prompt keeps it to this task: change only the files the task names, run
  the task's own check (not the goal's acceptance), and add only the smallest
  stub (or say so) when the check needs another task's work; visual checks
  apply only when the task is visual work. It checks with the cheapest
  evidence (no self-built test tools or browser automation unless the task
  asks), starts servers with `process_start` and stops them before
  reporting, reads image files instead of opening them on screen, and does
  not debug the environment. A fix-round brief says "Fix these findings
  only; do not add other work."
- **Handoff:** finishing with a short report means the work is ready for
  review. If it cannot do the task as given it calls
  `declare_blocker(reason)`, which ends its run; no reviewer runs and the
  task is re-planned.
- **Last message (guidance):** what it did and the commands it ran, how it
  checked the result, how to start and check the app (the reviewer has its
  own screen and starts it itself), and anything it could not do. It need not list
  changed files; the runtime appends them.

### result_reviewer (Result Reviewer)

- **Purpose:** check the Task Executor's work on one task itself; it does
  not fix anything. It judges only the task's listed requirements (the goal
  summary is context only): the executor's report is claims to verify, each
  requirement is checked with the cheapest reliable evidence, reusing the
  executor's commands and tests instead of building new test tools, then it
  looks once more for gaps the user would notice. It approves when every
  requirement is met and mentions extra or out-of-scope work in the review
  instead of requesting a fix for it; `request_fix` findings quote the
  requirement they are about. It does not debug the environment: when a
  check is blocked it uses another way or reports what it could not check.
  For visual results it starts the app itself and states what the zoomed
  screenshot shows against the expected value.
- **Verdict:** exactly one of `approve_result(review)`,
  `request_fix(findings)` (a fresh Task Executor fixes) or
  `request_replan(reason)` (the task is too big or wrong); each ends its
  run. Finishing without a verdict gets one reminder and then counts as a
  failed reviewer. At the fix cap `request_fix` refuses with an error
  naming `approve_result` and `request_replan`, and the run goes on.

## Supervision

A supervisor gets a subagent's last message by default. When it needs more,
it inspects or questions the agent instead of forcing a retry. The tools
(`runtime/supervision.py`) only see agents inside the caller's scope:

| Supervisor | Scope |
|---|---|
| `information_digester` | Every agent in the session, including the main agent and other workers |
| `main` | Agents descending from it through `parent_id` or `worker_id`: its workers and their subagents (not itself) |

Subagents other than the Information Digester have no supervision tools.

| Tool | Behavior |
|---|---|
| `list_agents()` | One line per agent in scope: id, role, status, title, parent, first 120 characters of the result. |
| `read_transcript(agent_id, from_seq=0, to_seq=None)` | Numbered `#N role: text` lines; at most 200 lines per call. |
| `search_transcripts(query, agent_ids=None)` | FTS5 keyword search (BM25 order) over in-scope transcripts, at most 30 hits. |
| `ask_agent(agent_id, question)` | Resumes a finished (`done`, `failed` or `cancelled`) agent with the question as a new user message in its own transcript, waits, and returns its answer. A running, paused or interrupted agent returns an error suggesting `read_transcript`. The main agent is never asked (resuming it would rebuild it without its worker tools and write into the user's chat); the Information Digester gets an error pointing to `read_transcript` and `search_transcripts`. |

Out-of-scope ids return `error: no agent <id> in your scope`.

## Memory (every role)

- `recall`: read back compacted history by `query` (keywords, or a regex),
  `ref` (one `#N` message), `from_seq` + `to_seq`, `note`, or `tag`.
- `pin(key, text?, remove?)`: standing context shown in every compaction
  summary (key up to 40 characters, text up to 500).
- `mark`: label a stretch of work as a note (`open`/`close` a tag, or a past
  `from_seq`/`to_seq` range).
