# tinycua-backend

FastAPI server exposing the TinyCUA runtime over REST + SSE, serving the web UI
build, plus a thin `tinycua` CLI client that talks only to the HTTP API.

```bash
uv sync
uv run tinycua-server                     # http://127.0.0.1:8765 (loopback, no auth)
uv run tinycua-server --port 9000 --data-dir ./data
uv run pytest
```

- Data dir: `--data-dir`, else `$TINYCUA_DATA_DIR`, else `~/.local/share/tinycua`.
- Web build: `$TINYCUA_WEB_DIST`, else `../tinycua-web/dist`; served at `/` with SPA
  fallback when present.
- API: `/api/...` (settings, model profiles, sessions, messages, agents, SSE
  events, changes, approvals, export). OpenAPI schema at `/openapi.json`.
  Errors are `{"error": {"code": "...", "message": "..."}}`.

## CLI

```bash
tinycua profiles add --name local --base-url http://127.0.0.1:9091/v1 --model my-model
tinycua sessions create --title demo --workdir "$PWD" --mode ask
tinycua send SESSION "Create hello.txt" --wait      # reply + agent tree
tinycua send SESSION "Explain this repo" --stream   # live output
tinycua agents SESSION
tinycua control AGENT pause|resume|cancel [--message M]
tinycua approve APPROVAL_ID [--deny]
tinycua export SESSION --format jsonl -o trace.jsonl
tinycua settings --set max_parallel_llm=2
```

Use `--url` (default `http://127.0.0.1:8765`) for another server. API errors
print `error: <message>` and exit 1.
