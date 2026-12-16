# TinyCUA beta release

Version `0.2.0b0` of `tinycua` and `tinycua-backend`. This document says what
changed since the prototype. For how the beta is built, see
[docs/beta/architecture.md](docs/beta/architecture.md).

## Summary

The prototype was a command-line agent loop that kept everything in memory.
The beta is a local server with a web UI: a main agent that you talk to,
workers that it starts and controls, and a database that records everything
they do. The runtime was rewritten rather than extended; the SDK was kept and
extended.

| Area | Prototype | Beta |
|---|---|---|
| How you use it | `tinycua run` in a terminal | Web UI in the browser, plus a `tinycua` CLI client |
| Process model | One agent loop per command | One long-running server (`tinycua-server`) |
| Agent model | A queue of nodes run in sequence in one loop | A persistent main agent and long-running workers, each with short-lived subagents |
| State | In memory, lost when the command ends | SQLite database, kept across restarts |
| API | None | REST API with a live event stream (SSE) |
| Watching and control | Terminal output | Live chat, agent table, trace, tasks, file changes and screen; pause, resume, cancel, steer |
| File safety | Tool approval in the SDK | Bubblewrap sandbox for every role but one, a change log with revert, and approvals |
| Screen control | None | One virtual display per agent with capture and input tools |
| Install | From source | One-command installers, and a Docker image |

## What is new

### Agents

- **Main agent and workers.** One main agent per session talks to you and
  starts workers. A worker runs on its own and reports back when it ends, so
  you can keep talking to main meanwhile.
- **Seven roles**, each seeing only what it needs: main, Information
  Digester, Fact Finder, Task Analyzer, Task Assessor, Task Executor and
  Result Reviewer.
- **Delegation chains with explicit verdicts.** A plan is proposed and then
  assessed; a task is executed and then reviewed. A checker must approve
  with a tool call, and a failed agent never counts as approval.
- **Goals, tasks and facts** per worker, stored and shown in the UI.
- **Supervision instead of forced retries.** Supervisors read and search
  other agents' transcripts and can ask a finished agent a question.
- **Compaction with memory tools.** Long histories are summarised without a
  model call, and agents get back what was cut with `recall`, `pin` and
  `mark`.
- **Rewind.** Edit or resend one of your messages: the session goes back to
  before it and the file changes made since are undone.

### Safety

- **Sandbox.** Every role except the Task Executor runs under bubblewrap and
  writes to its own overlay folder, never to your files.
- **Change log.** Every real file change is recorded with a diff and can be
  reverted.
- **Approvals.** In Ask mode, a tool call that changes real files or uses the
  screen waits for your decision. YOLO mode runs them without asking.

### Tools

- Background processes, a Python environment and a browser per agent.
- Screen tools: capture, list windows, launch an app, click, type, press
  keys, scroll.
- Web fetch, and web search through a SearXNG server when one is configured.

### Server and API

- `tinycua-server`: a FastAPI server on `http://127.0.0.1:48765`.
- A REST API for sessions, messages, agents, approvals, file changes, work,
  settings, model profiles, folders and attachments.
- A per-session event stream that replays what you missed after a
  reconnect.
- The `tinycua` command is now a client of this API.

### Web UI

- Chat with the main agent, with streamed text, reasoning and tool calls.
- A side panel with tabs: Agents, Tasks, Trace, Changes and Screen.
- A session list with live and "needs you" marks.
- Settings for model profiles, limits, web search, storage and display.
- A folder picker for the session workdir, file attachments, and edit and
  resend of a sent message.

### SDK

- `AgentRun`: one agent conversation that can be paused, resumed, steered and
  cancelled, with hooks around model calls and tool calls.
- A tool can end the run (`StopRun`), which chains use for verdicts.
- `tinycua_sdk.testing`: helpers for testing agents without a model.

### Install

- `install.sh` (Linux and macOS) and `install.ps1` (Windows): one command to
  install or update.
- On Linux TinyCUA is installed on the computer. On macOS and Windows it
  runs in Docker, because it needs Linux.
- `compose.yml` and `.env.example` for running in Docker by hand.

## What was removed

These exist on the `prototype` branch and are not part of the beta:

- The node-based loop (`tinycua/loops/`): the query analyst, route
  classifier, node queue and response node.
- `tinycua run` and the other prototype commands.
- `src/tinycua-benchmark` and `src/experiment`: the benchmark harness and
  the evaluation results.

## Changes to know about

- **Default port is `48765`.** Earlier beta builds used `8765`.
- **One approval mode for all sessions.** Ask or YOLO is a global setting;
  changing it changes every session, including running ones.
- **Docker mounts the workspace under its own path** on Linux and macOS, so
  a file has the same path in the container and on your computer. On Windows
  it is `/workspace`.

## Known limits

- **No authentication.** The server listens on `127.0.0.1` only; do not
  expose the port.
- **Linux only without Docker.** The sandbox needs bubblewrap and the screen
  tools need Xvfb.
- **A rewind cannot be undone.** The messages, agents, tasks and facts after
  the chosen message are deleted.
- **Deleting a session leaves its goals, tasks, facts and pins in the
  database.** They are no longer shown, but the rows are not removed.
- **`install.ps1` and the macOS path of `install.sh` have not been run** on
  those systems yet.
- **No automated checks run on pull requests.**

## Install

See [Quick start](README.md#quick-start) in the README.

## More documentation

- [docs/beta/architecture.md](docs/beta/architecture.md): system overview,
  database, API and web UI.
- [src/tinycua/docs/architecture.md](src/tinycua/docs/architecture.md): the
  runtime in detail.
- [src/tinycua/docs/roles.md](src/tinycua/docs/roles.md): the roles and
  their tools.
- [src/tinycua-backend/README.md](src/tinycua-backend/README.md): the API
  and CLI reference.
- [src/tinycua-web/README.md](src/tinycua-web/README.md): the web UI.
