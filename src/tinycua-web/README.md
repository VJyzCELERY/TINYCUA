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
`http://127.0.0.1:48765`, see `vite.config.ts`), so start the backend first:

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

- **Routes:** `#/s/<session id>` opens a session, `#/settings/<section>`
  opens Settings (session, profiles, limits, web, storage, notifications,
  display). With no model profile the app shows a first-run page that saves
  a profile, offers a connection test, and then starts a session.
- **Session rail:** sessions grouped by day with live and "needs you" marks
  (other sessions are polled every 30 s and on focus), a filter (All, Needs
  you, Live, Ended), collapse, and a session menu (right-click or the
  context-menu key): Open in new browser tab, Rename, Export, Delete.
  Projects, pins, unread, archive and fork wait for the backend additions.
- **Top bar / call strip:** title, workdir, read-only model label (or "No
  model profile"), approval-mode label that opens the session settings,
  status counts (the "need" count jumps to the next approval, or lists all
  when two or more wait), interrupted workers with Resume all, connection
  state, and the side-panel toggle.
- **Chat:** the main agent's conversation with a detail setting (Normal,
  Reasoning, Verbose), worker report labels, inline approval cards (deny
  reason, outcome text, steer delivery state), a worker row above the
  composer, a "Since you were away" summary, and a message queue while the
  main turn runs. Failed sends keep the text and offer Retry. Messages, tool
  arguments and results have Copy.
- **Composer:** draft kept per session, model picker ("Applies from the next
  turn"), attachments by button, drag and drop and paste (hidden with a
  reason when the server lacks the upload endpoint).
- **Agent chips:** agent ids (`<role>-<8 hex>`) render as chips that open
  the agent's trace in the side panel. Ids inside fenced code stay text.
- **Side panel:** closable tabs (Left/Right switch, Delete closes), a new-tab
  page with search over agents, tasks and files, expand (⤢) and hide (▯),
  a resizable width (`tinycua-panel-width`), and per-session tabs. Below
  900 px it is a full-screen sheet; below 600 px the session rail opens as
  an overlay.

| Tab | Shows |
|---|---|
| Agents | Call-sheet table: status mark, role and title, current task, context bar (near full at 80 %), estimated t/s, pause, resume (with message), cancel. |
| Tasks | Per worker: goal with revision colours and changed-line markers, task tree with the agents that worked on each task, and facts linked to the agent that recorded them. |
| Trace | Session totals, agent and role pickers, token totals, context curve, links to the agent's changed files and screen; Conversation or Steps view. Steps filter by kind and tool, search with next/previous, and show per-step tokens, running total and t/s. |
| Changes | Diffs with revert, a link to the agent that made each change, and line comments: sent to that agent as a resume message while it is live, otherwise drafted for the main agent. |
| Screen | Latest frame per agent, agent status and waiting approvals, and a filmstrip of every frame (capture time; a step link when the server lists frames; "pruned" when the image is gone). |

- **Keyboard:** ⌘K / Ctrl+K command palette, `A` next approval, Esc
  interrupts the main turn (or restores an expanded panel), `1`–`5` open
  views, `?` lists the shortcuts.
- **Notifications:** opt-in in Settings; when the tab is hidden, approvals,
  finished workers and failures notify (at most one per session per 10 s).

The theme follows `prefers-color-scheme` until changed in Settings → Display
(stored in `localStorage`). Generation speed is estimated in the browser
from stream timing and can be hidden there too.

Newer backend routes (goal history, frame list, attachments, profile test,
context fields) are detected per response; on an older server the UI uses
the fallbacks described in `docs/ui-redesign/spec.md`.

## Layout

- `src/api/`: typed client (`client.ts`; errors are `ApiError` with the
  contract's `code`/`message`) and the SSE hook (`useEventStream.ts`; the
  browser reconnects and resumes with `Last-Event-ID`).
- `src/state/`: pure reducers. `session.ts` folds events into the agent
  tree, the main agent's live stream, approvals, usage and screen frames
  (persisted events are deduplicated by `seq`); `chat.ts` turns stored
  messages into chat items.
- `src/components/`: shell (`TopBar`, `CommandPalette`), `rail/`, `chat/`,
  `panel/` (side panel and launcher), `panels/`, `settings/` and `dialogs/`.
- `src/pages/`: `SettingsPage` and `FirstRun`.
- `src/hooks/`: shortcuts, notifications, rail status and work polling.
