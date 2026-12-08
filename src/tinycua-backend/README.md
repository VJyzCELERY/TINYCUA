# tinycua-backend

FastAPI server exposing the TinyCUA runtime over REST + SSE, serving the web UI
build, plus a thin `tinycua` CLI client that talks only to the HTTP API.

```bash
uv sync
uv run tinycua-server        # http://127.0.0.1:8765
uv run pytest
```
