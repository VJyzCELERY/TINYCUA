# tinycua-backend Agent Notes

Follow the repository-level `AGENTS.md`. The API is the contract for the web UI
and for scripts; keep request/response models in pydantic and validate at the
boundary. The CLI client must depend only on HTTP, never on runtime imports.
