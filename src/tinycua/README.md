# tinycua

TinyCUA runtime library: the main agent, worker (Digester) orchestration,
role subagents, tools, copy-on-write sandbox, change snapshots, CUA virtual
display, and the SQLite store. The HTTP API lives in `../tinycua-backend` and
the web UI in `../tinycua-web`.

## Development

```bash
uv sync
uv run pytest
make lint
```

Live-model tests are opt-in: copy `.env.test.example` to `.env.test`, start an
OpenAI-compatible server, and run `TINYCUA_LIVE_LLM=1 uv run pytest -m live_llm`.
