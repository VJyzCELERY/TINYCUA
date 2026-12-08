# tinycua-web

React + Vite + Tailwind web UI for TinyCUA. In development the Vite server
proxies `/api` to the backend on `127.0.0.1:8765`; `npm run build` produces
`dist/`, which the backend serves. The UI talks only to the HTTP API contract
(REST + the per-session SSE stream).

```bash
npm install
npm run dev     # http://localhost:5173, backend must run on :8765
npm test
npm run lint
npm run build
```

## Layout

- `src/api/` typed client (`client.ts`, errors as `ApiError` with the contract
  `code`/`message`) and the SSE hook (`useEventStream.ts`; the browser
  reconnects and resumes with `Last-Event-ID`).
- `src/state/` pure reducers: `session.ts` folds events into the agent tree,
  the main agent's live stream, approvals, usage and screen frames (persisted
  events are deduplicated by `seq`); `chat.ts` turns stored messages into chat
  items (tool results paired with calls, worker reports recognised).
- `src/components/` shell (sidebar, top bar), `chat/`, `panels/` (Agents,
  Trace, Changes, Screen) and `dialogs/` (Settings, New session).

Keyboard: Enter sends, Shift+Enter inserts a newline, Esc closes dialogs,
Left/Right arrows move between side-panel tabs. The theme follows
`prefers-color-scheme` until toggled (stored in `localStorage`).
