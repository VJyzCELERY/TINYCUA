# tinycua-web

React + Vite + Tailwind web UI for TinyCUA. It talks only to the HTTP API
(REST plus the per-session SSE stream) described in
[../tinycua-backend/README.md](../tinycua-backend/README.md). The production
build in `dist/` is served by `tinycua-server`.

## Commands

```bash
npm install
npm run dev       # Vite dev server on http://localhost:5173
npm run build     # type-check (tsc -b) and build into dist/
npm test          # vitest (jsdom)
npm run lint      # oxlint
npm run preview   # serve the built dist/ locally
```

`make install`, `make build`, `make test`, `make lint` and `make clean`
(removes `dist/`) wrap the same commands.

## Development

The dev server proxies `/api` to `$TINYCUA_API_URL` (default
`http://127.0.0.1:8765`, see `vite.config.ts`), so start the backend first:

```bash
tinycua-server                # or: cd ../tinycua-backend && uv run tinycua-server
npm run dev
```

If the backend runs elsewhere, point the proxy at it:

```bash
TINYCUA_API_URL=http://127.0.0.1:9000 npm run dev
```

For normal use, run `npm run build` once and open the backend's URL; the
server serves `dist/` (or `$TINYCUA_WEB_DIST`) with an SPA fallback.

## UI overview

- **Sidebar:** new session, session list, settings.
- **Top bar:** session title, model profile picker, Ask/YOLO approval-mode
  toggle, sidebar and side-panel toggles, theme toggle.
- **Chat:** the main agent's conversation with collapsible reasoning,
  markdown, tool calls (diff-aware results), worker report cards, inline
  approve/deny cards for pending approvals, and a live stream of the current
  turn. A tool call shows up while its arguments stream (`llm.tool_delta`) as
  a "writing arguments… (N chars)" card with the last 2,000 characters, and
  becomes the normal tool card when it starts (the Trace view does the same).
  Enter sends, Shift+Enter inserts a newline, Stop interrupts the main
  turn.
- **Agent chips:** agent ids (`<role>-<8 hex>`) in markdown text, worker
  report cards and tool calls that address an agent (`agent_id` or
  `worker_id` argument) render as chips (role, short id, status dot; the
  tooltip has the full id, status, task and title). Clicking one opens that
  agent's trace in the side panel. Ids inside fenced code blocks stay text.
- **Side panel tabs** (Left/Right arrows switch tabs):

| Tab | Shows |
|---|---|
| Agents | Live agent tree with status, hold indicator and short agent id (full id in the tooltip, copy button); pause, resume, cancel. Selecting an agent opens its trace. |
| Tasks | Per worker: status, current goal (collapsed to "Goal vN — <summary>", the full goal when expanded), task tree with statuses and results, and recorded facts (source and agent). Refreshes when work tools finish or a worker ends. Selecting a worker opens its trace. |
| Trace | Message timeline of the selected agent (default: main) with token usage, and JSON/JSONL export links. |
| Changes | Recorded file changes with diffs and revert. |
| Screen | Each agent has its own virtual display. Shows the latest frame of the agent that captured last, with a "Screen of" picker for the other agents with frames. |

- **Dialogs:** Settings (model profiles with "Fetch models", max parallel LLM
  calls, max agent iterations, max fix rounds per task, SearXNG URL, private fetch, retention) and New session (title,
  workdir, profile, approval mode; server-side workdir errors are shown
  inline). Esc closes dialogs.

The theme follows `prefers-color-scheme` until toggled in the top bar
(stored in `localStorage`).

## Layout

- `src/api/`: typed client (`client.ts`; errors are `ApiError` with the
  contract's `code`/`message`) and the SSE hook (`useEventStream.ts`; the
  browser reconnects and resumes with `Last-Event-ID`).
- `src/state/`: pure reducers. `session.ts` folds events into the agent
  tree, the main agent's live stream, approvals, usage and screen frames
  (persisted events are deduplicated by `seq`); `chat.ts` turns stored
  messages into chat items.
- `src/components/`: shell (`Sidebar`, `TopBar`), `chat/`, `panels/` and
  `dialogs/`.
