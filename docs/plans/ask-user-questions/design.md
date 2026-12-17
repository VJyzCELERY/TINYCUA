# Design Document: Ask-user questions for planning agents

**Spec**: `./spec.md`
**Status**: Complete
**Last Updated**: 2026-12-17

Primary issue: [VJyzCELERY/TINYCUA#217](https://github.com/VJyzCELERY/TINYCUA/issues/217)

## Overview

A new runtime service, `Questions`, follows the existing `Approvals` pattern:

1. It keeps the pending question set in memory, keyed by id.
2. It publishes an event.
3. It sets a blocking agent status.
4. It awaits an `asyncio.Future` that an API call resolves.

Unlike `Approvals`, it adds no table. A pending set only matters while its agent waits in this process, and the question and answer are already persisted as the agent's tool call and tool result (`messages`) and as events (`events`). The other difference is that the wait happens inside a tool body rather than in a `before_tool` guard, and the future resolves to answer text rather than a boolean. The registry gains an `ask_user` tool kind, which only the four planning roles list. That one place makes every chain, including replans, get the tool automatically, and keeps it away from execution roles.

`Conductor.send` checks, before it takes the session lock, whether main has a pending question set. If it does, the chat text answers that set. This is needed because main's own turn holds the lock while it waits.

The backend adds two routes that mirror the approval routes. The web UI adds a question card and treats the new status like `awaiting_approval` everywhere attention is computed.

## Architecture

### Components and Interactions

```text
agent (main / digester / analyzer / assessor)
  └─ ask_user(questions) ──► Questions.ask(session, agent, questions)
        │  validate → keep set in memory (pending)
        │  publish question.asked {id, questions}
        │  host.set_status(agent, "awaiting_input")
        │  await future ◄───────────────────────────────┐
        │  host.set_status(agent, "running")            │
        └─ return formatted answer text (tool result)   │
                                                        │
web QuestionCard ─► POST /api/questions/{id}/answer ─► Questions.answer(id, answers)
                                                        │  validate → remove from pending
                                                        │  publish question.answered
                                                        └─ future.set_result(text)

POST /api/sessions/{id}/messages ─► Conductor.send
   └─ main has a pending set? ─► Questions.answer(id, text for every question); return
      (checked before the session lock, which main's waiting turn holds)
```

The answer only resolves the future that the asking tool call awaits. Nothing is steered, queued, or relayed through a parent agent, so routing goes straight to the agent that asked.

Interrupts need no special handling. A user message interrupt-pauses running subagents at their next checkpoint. An in-flight `ask_user` call stays answerable, its agent pauses after the call returns, and `auto_resume` releases it. A pending tool approval already behaves this way.

### Affected Components

| Component | Change Type | Notes |
|---|---|---|
| `tinycua/runtime/questions.py` | New | `Questions`: an in-memory pending map with `ask`, `answer`, `pending_for`, and `list`, plus `tool(session_id, agent_id)` that builds `ask_user`. |
| `tinycua/roles/registry.py` | Modified | `ask_user` tool kind; added to the tool tuples of `main`, `information_digester`, `task_analyzer`, and `task_assessor`; `RoleContext.questions`. |
| `tinycua/runtime/app.py` | Modified | Builds `Questions` and passes it into role contexts. |
| `tinycua/runtime/worker.py` | Modified | Passes `questions` into `RoleContext` (`contexts`). |
| `tinycua/runtime/agents.py` | Modified | `recover` also marks `awaiting_input` agents `interrupted` (held). |
| `tinycua/runtime/conductor.py` | Modified | `send` answers main's pending set before taking the lock. |
| `tinycua/roles/prompts/{main,information_digester,task_analyzer,task_assessor}.md` | Modified | When and how to use `ask_user`; the Digester's `NEEDS_INPUT` guidance points to `ask_user`. |
| `tinycua/docs/roles.md`, `docs/architecture.md` | Modified | Tool-kind row, role table, status list, events, and how pending question sets are held. |
| `tinycua-backend/tinycua_backend/app.py`, `models.py` | Modified | `GET /api/sessions/{id}/questions`, `POST /api/questions/{id}/answer`, and the `AnswerIn` model. |
| `tinycua-backend/README.md` | Modified | API list. |
| `tinycua-web/src/api/{types,client}.ts` | Modified | `QuestionSet` type, the `awaiting_input` status, and the client calls. |
| `tinycua-web/src/components/chat/QuestionCard.tsx` | New | Card with options, per-question free text, and submit. |
| `tinycua-web/src/components/chat/{ChatView,AgentConversation}.tsx` | Modified | Render pending cards for the shown agent or session. |
| `tinycua-web/src/state/{session,workers,away}.ts`, `components/{StatusMark,statusGroups}.ts(x)`, `components/rail/SessionRail.tsx`, `hooks/notifications.ts` | Modified | `awaiting_input` is treated as "needs you"; pending questions count toward attention and the away summary. |

## Data Model

| Entity or Schema | Change | Migration / Compatibility |
|---|---|---|
| Pending question set (in memory) | New, not persisted. One entry per waiting `ask_user` call: `id` (`qst-<12 hex>`), `session_id`, `agent_run_id`, `questions` (list of `{question, options:[{label, description?}]}`), `created_at`, and the `Future` the call awaits. Removed when answered or cancelled. | No schema change and no migration. A restart empties it, which matches the agents: they become `interrupted` and nothing waits any more. |
| Question history | No new storage. The question is the `ask_user` tool call's arguments and the answer is its tool result, both in `messages`; `question.asked` and `question.answered` are persisted in `events`. | Existing tables, unchanged. |
| `agent_runs.status` | New value `awaiting_input` | The column has no CHECK constraint, so no migration is needed. It is not in `TERMINAL`. `AgentHost.recover` currently marks only `pending`, `running`, and `paused` agents as `interrupted`, so `awaiting_input` is added to that list. Without it, an agent waiting at a restart would stay in a status nothing can resume. |
| Events | New `question.asked {id, questions}` and `question.answered {id, status, answers?}` | Additive. Older clients ignore unknown event types. |

## API / Interface Contracts

| Interface | Input | Output | Failure Behavior |
|---|---|---|---|
| Tool `ask_user` | `questions`: 1 to 4 items of `{question: str ≤ 500, options: 2 to 4 items of {label: str ≤ 80, description?: str ≤ 200}}`. Labels must be unique within a question. | Text, one block per question: `Q<n>: <question>`, then `A: <label>`, `A: <text>`, or `A: <label> (note: <text>)`. | Invalid shape: `error: <reason>`, nothing stored, and the run continues. Cancelled run: the set is removed from the pending map, `question.answered` is published with status `cancelled`, and the `CancelledError` propagates. |
| `Questions.answer(id, answers)` | `answers`: one `{choice?, text?}` per question. `choice` is a 0-based index, and `text` is ≤ 4000 characters after strip. | `True` when settled. | Unknown or not pending: `False`. Wrong count, out-of-range choice, or a question with neither choice nor text: `ValueError`, and the set stays pending. |
| `GET /api/sessions/{id}/questions` | None | The session's pending question sets: a list of `{id, agent_run_id, questions, created_at}`, oldest first. The web uses this, not event replay, as the source of truth for open cards. | Unknown session: 404. |
| `POST /api/questions/{id}/answer` | `{answers: [{choice: int \| null, text: str \| null}]}` | `{id, status: "answered", answers}` | Not pending (unknown, already answered, or cancelled): 404 `not_found`. Invalid answers: 422 with the reason. |
| `Conductor.send` (main waiting) | The chat text | `None` (no new reply; main continues its waiting turn) | The text is used as `text` for every question. If the set settled in the meantime, the message is handled as a normal turn. |

## Implementation Phases

### Phase 1 - MVP

- [ ] Runtime: the `Questions` service and `ask_user` tool, registry wiring, app wiring, `awaiting_input` in `AgentHost.recover`, the Conductor chat-answer path, and the prompts.
- [ ] Backend: models, the two routes, and API tests.
- [ ] Web: types and client, the `QuestionCard`, status and attention wiring, and tests.
- [ ] Documentation: `roles.md`, `architecture.md`, and the backend README.

## Technical Decisions

1. **Decision**: Wait inside the tool body with a future, using the `Approvals` shape.
   - **Reason**: This is the smallest change and is already proven for blocking, cancellation, and restart. It delivers the answer only to the awaiting call.
   - **Alternatives Considered**:
     - End the run with `StopRun` and resume it with the answer as a steer message. That is more moving parts, and it breaks chains that await their agent's end.
     - Relay through main. This is what the issue rejects.
2. **Decision**: Hold pending question sets in memory, with no new table, and use a distinct `awaiting_input` status.
   - **Reason**: A pending set is only meaningful while its agent waits in this process, and the transcript and event log already keep the question and answer. No table means no migration and no restart cleanup. A distinct status lets the UI show a question card rather than an approval card.
   - **Alternatives Considered**:
     - A `questions` table like `approvals`. It adds a migration and restart cleanup for history that is already stored elsewhere.
     - Reusing `approvals` with a special `tool_name`. This mixes two meanings and complicates both UIs.
3. **Decision**: Grant `ask_user` through a registry tool kind on the four roles.
   - **Reason**: There is one source of truth. Replan chains and both session modes get it with no special cases, and execution roles cannot get it.
   - **Alternatives Considered**: Add it in `spec_for` per chain. That scatters the rule, and it is easy to miss a replan or main.
4. **Decision**: Allow 1 to 4 questions, each single-select with 2 to 4 options and an always-present free-text field.
   - **Reason**: This was chosen by the issue owner, and it matches Claude Code's question tool. Multi-select is left out (YAGNI).
   - **Alternatives Considered**: One question per call, or adding multi-select.
5. **Decision**: Answer main's pending question from a chat message before taking the session lock.
   - **Reason**: Main's waiting turn holds the lock, so a normal turn would deadlock until the card is used.
   - **Alternatives Considered**: Card only, with messages queued (the composer looks stuck). A message that cancels the question (this loses the user's intent).

## Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Agents over-ask and slow planning. | Medium | Medium | The prompts limit `ask_user` to real ambiguities that change the plan, and a manual check is part of verification. |
| A process restart while waiting leaves a tool call without a result in history. | Low | Medium | The in-memory pending map starts empty, and `AgentHost.recover` (extended to `awaiting_input`) marks the agent `interrupted`, so the existing resume flow applies. A test covers it. |
| After a restart, replayed `question.asked` events have no matching `question.answered`. | Medium | Low | The web takes open cards from `GET /api/sessions/{id}/questions`, not from event replay, as it already does for approvals. A web state test covers it. |
| A race between the chat-answer path and a card answer. | Low | Low | `answer` removes the set from the pending map only once, on the event loop. The loser gets `False` or 404, and the chat text then runs as a normal turn. |
| The web misses a status branch and shows `awaiting_input` as unknown. | Medium | Low | Add the status to the `AgentStatus` type so TypeScript flags every exhaustive map, plus state and component tests. |
| A parallel `ask_user` call alongside other tool calls in one LLM turn. | Low | Low | Each call is its own set and its own future. They are answered independently. |

