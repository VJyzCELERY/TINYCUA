# tinycua

TinyCUA runtime library: the main agent, worker (Information Digester) orchestration,
role subagents, tools, copy-on-write sandbox, change snapshots, CUA virtual
display, and the SQLite store. The HTTP API lives in `../tinycua-backend` and
the web UI in `../tinycua-web`.

## Development

```bash
uv sync
uv run pytest
make lint
```

Screen (CUA) tools need `Xvfb` on `PATH`; each session gets its own virtual
display and never uses the user's `DISPLAY` or Wayland session. Their tests
skip when `Xvfb` is missing.

Agents run Python on their own `uv`-installed CPython 3.12 under the data
directory, so keep `uv` on the server's `PATH`. Without it (or when the
install fails) TinyCUA logs a warning and agents use the system Python.

Live-model tests are opt-in: copy `.env.test.example` to `.env.test`, start an
OpenAI-compatible server, and run `TINYCUA_LIVE_LLM=1 uv run pytest -m live_llm`.
