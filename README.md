# TINYCUA

TinyCUA is a local, web-based agent harness built for small language models.
It decomposes *context exposure*: a persistent **main agent** talks to you and
controls long-running **workers**; inside each worker a **Digester** plans and
judges while focused subagents (fact finders, drafter, assessor, executor,
reviewer) each see only their own brief.

> Status: beta in progress on the `beta` branch.

## Subprojects

- `src/tinycua-sdk` — agent loop SDK (OpenAI-compatible providers, tools, run control)
- `src/tinycua` — runtime: main agent, workers, tools, sandbox, store, CUA display
- `src/tinycua-backend` — HTTP API (REST + SSE) and `tinycua` CLI client
- `src/tinycua-web` — React web UI
- `src/tinycua-finetune` — fine-tuning project

## Development

```bash
make install
make lint
make test
```
