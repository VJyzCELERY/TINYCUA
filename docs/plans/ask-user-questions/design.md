# Design Document: Ask-user questions for planning agents

**Spec**: `./spec.md`
**Status**: Complete
**Last Updated**: 2026-12-17

Primary issue: [VJyzCELERY/TINYCUA#217](https://github.com/VJyzCELERY/TINYCUA/issues/217)

## Overview

A question is not a separate entity. It is an `ask_user` tool call whose result is pending until the user sends an answer. The tool call's own id identifies it, its arguments are the questions, and its tool result is the answer. All three are already stored in the session (`messages`), so there is no new table and no new id.

A new runtime service, `Questions`, intercepts `ask_user` in the `before_tool` guard. That is the same hook `Approvals` uses, and the role builder already installs it for every role at `roles/registry.py:234`. For an `ask_user` call, the guard:

1. Validates the arguments.
2. Keeps the pending call in memory, keyed by the tool call id.
3. Publishes `question.asked` and sets the agent's status to `awaiting_input`.
4. Awaits an `asyncio.Future` until the user sends an answer.
5. Returns the formatted answer. The SDK uses a non-`None` guard return as the tool result, so the answer reaches only the call that asked.

The registry gains an `ask_user` tool kind, which only the four planning roles list. That one place makes every chain, including replans, get the tool automatically, and keeps it away from execution roles.

The whole mechanism lives in `tinycua`. The SDK needs no change: it already passes each call with its id to `before_tool` and uses the return value as the result. The LLM provider sees nothing new. The streamed LLM call that produced `ask_user` has already finished, no stream stays open while the user thinks, and the answer arrives in the next LLM request as an ordinary tool result. The wait also holds no LLM gate slot, because `llm_slot` wraps only the LLM call and not tool execution, so other agents keep running.

`Conductor.send` checks, before it takes the session lock, whether main has a pending `ask_user` call. If it does, the chat text answers that call. This is needed because main's own turn holds the lock while it waits.

The backend adds two routes that mirror the approval routes. The web UI adds a question card and treats the new status like `awaiting_approval` everywhere attention is computed.

## Architecture

### Components and Interactions

```text
agent (main / digester / analyzer / assessor)
  └─ LLM response contains tool call ask_user {id: call_id, arguments: {questions}}
       └─ SDK before_tool(ctx, call) ──► Questions.intercept(session, agent, call)
            │  validate arguments (invalid → return error result, nothing pending)
            │  pending[call_id] = {agent, questions, future}
            │  publish question.asked {call_id, questions}
            │  host.set_status(agent, "awaiting_input")
            │  await future ◄──────────────────────────────────┐
            │  host.set_status(agent, "running")               │
            └─ return formatted answer text = tool result      │
                                                               │
web QuestionCard ─► POST /api/questions/{call_id}/answer ─► Questions.answer(call_id, answers)
                                                               │  validate → pop pending[call_id]
                                                               │  publish question.answered
                                                               └─ future.set_result(text)

POST /api/sessions/{id}/messages ─► Conductor.send
   └─ main has a pending ask_user call? ─► Questions.answer(call_id, text for every question); return
      (checked before the session lock, which main's waiting turn holds)
```

The call counts as answered only when the user sends: the card's submit, or for main a chat message. Choosing an option or typing in the card is a local draft and changes nothing on the server. An incomplete submit is rejected and the call stays pending. There is no timeout and no automatic answer.

The answer only resolves the future of the tool call that asked. Nothing is steered, queued, or relayed through a parent agent, so routing goes straight to the agent that asked.

The guard checks `ask_user` first and otherwise falls through to the approval guard. `ask_user` is not a gated tool, so it never asks for approval.

The `ask_user` tool body is never reached while the guard is installed. It returns `error: ask_user is handled by the runtime` so a misconfigured spec fails loudly instead of hanging.

Interrupts need no special handling. A user message interrupt-pauses running subagents at their next checkpoint. A pending `ask_user` call stays answerable, its agent pauses after the call returns, and `auto_resume` releases it. A pending tool approval already behaves this way.

### Affected Components

| Component | Change Type | Notes |
|---|---|---|
| `tinycua/runtime/questions.py` | New | `Questions`: an in-memory map of pending `ask_user` calls keyed by tool call id, with `intercept`, `answer`, `pending_for`, and `list`, plus the `ask_user` tool definition (schema only). |
| `tinycua/roles/registry.py` | Modified | `ask_user` tool kind; added to the tool tuples of `main`, `information_digester`, `task_analyzer`, and `task_assessor`; `RoleContext.questions`; the `before_tool` built at line 234 tries `Questions.intercept` first, then the approval guard. |
| `tinycua/runtime/app.py` | Modified | Builds `Questions` and passes it into role contexts. |
| `tinycua/runtime/worker.py` | Modified | Passes `questions` into `RoleContext` (`contexts`). |
| `tinycua/runtime/agents.py` | Modified | `recover` also marks `awaiting_input` agents `interrupted` (held). |
| `tinycua/runtime/conductor.py` | Modified | `send` answers main's pending `ask_user` call before taking the lock. |
| `tinycua/roles/prompts/{main,information_digester,task_analyzer,task_assessor}.md` | Modified | When and how to use `ask_user`; the Digester's `NEEDS_INPUT` guidance points to `ask_user`. |
| `tinycua/docs/roles.md`, `docs/architecture.md` | Modified | Tool-kind row, role table, status list, events, and that a question is a pending `ask_user` tool call. |
| `tinycua-backend/tinycua_backend/app.py`, `models.py` | Modified | `GET /api/sessions/{id}/questions`, `POST /api/questions/{call_id}/answer`, and the `AnswerIn` model. |
| `tinycua-backend/README.md` | Modified | API list. |
| `tinycua-web/src/api/{types,client}.ts` | Modified | `PendingQuestion` type, the `awaiting_input` status, and the client calls. |
| `tinycua-web/src/components/chat/QuestionCard.tsx` | New | Card with options, per-question free text, and submit. |
| `tinycua-web/src/components/chat/{ChatView,AgentConversation}.tsx` | Modified | Render pending cards for the shown agent or session. |
| `tinycua-web/src/state/{session,workers,away}.ts`, `components/{StatusMark,statusGroups}.ts(x)`, `components/rail/SessionRail.tsx`, `hooks/notifications.ts` | Modified | `awaiting_input` is treated as "needs you"; pending questions count toward attention and the away summary. |
| `tinycua-sdk` | Unchanged | Existing `before_tool` contract is enough. |

## Data Model

| Entity or Schema | Change | Migration / Compatibility |
|---|---|---|
| Pending `ask_user` call (in memory) | New, not persisted. Keyed by the tool call id the SDK already assigns. Holds `session_id`, `agent_run_id`, the validated `questions` (list of `{question, options:[{label, description?}]}`), `created_at`, and the `Future` the guard awaits. Removed when answered or cancelled. | No schema change and no migration. A restart empties it, which matches the agents: they become `interrupted` and nothing waits any more. |
| Question and answer | No new storage. The question is the `ask_user` tool call's arguments and the answer is its tool result, both in `messages`; `question.asked` and `question.answered` are persisted in `events`. | Existing tables, unchanged. |
| `agent_runs.status` | New value `awaiting_input` | The column has no CHECK constraint, so no migration is needed. It is not in `TERMINAL`. `AgentHost.recover` currently marks only `pending`, `running`, and `paused` agents as `interrupted`, so `awaiting_input` is added to that list. Without it, an agent waiting at a restart would stay in a status nothing can resume. |
| Events | New `question.asked {call_id, questions}` and `question.answered {call_id, status, answers?}` | Additive. Older clients ignore unknown event types. |

## API / Interface Contracts

| Interface | Input | Output | Failure Behavior |
|---|---|---|---|
| Tool `ask_user` (schema) | `questions`: 1 to 4 items of `{question: str ≤ 500, options: 2 to 4 items of {label: str ≤ 80, description?: str ≤ 200}}`. Labels must be unique within a question. | Tool result text, one block per question: `Q<n>: <question>`, then `A: <label>`, `A: <text>`, or `A: <label> (note: <text>)`. | See `Questions.intercept`. |
| `Questions.intercept(session_id, agent_id, call)` | The SDK `call` `{id, name, arguments}`. | `None` for any tool other than `ask_user`. For `ask_user`, the answer text once the user sends it. | Invalid arguments: returns `error: <reason>`, nothing pending, and the run continues. Cancelled run: pops the pending call, publishes `question.answered` with status `cancelled`, and re-raises `CancelledError`. A duplicate pending call id is rejected with an error result. |
| `Questions.answer(call_id, answers)` | `answers`: one `{choice?, text?}` per question. `choice` is a 0-based index, and `text` is ≤ 4000 characters after strip. | `True` when the call's result is set. | Not pending: `False`. Wrong count, out-of-range choice, or a question with neither choice nor text: `ValueError`, and the call stays pending. |
| `GET /api/sessions/{id}/questions` | None | The session's pending `ask_user` calls: a list of `{call_id, agent_run_id, questions, created_at}`, oldest first. The web uses this, not event replay, as the source of truth for open cards. | Unknown session: 404. |
| `POST /api/questions/{call_id}/answer` | `{answers: [{choice: int \| null, text: str \| null}]}` | `{call_id, status: "answered", answers}` | Not pending (unknown, already answered, or cancelled): 404 `not_found`. Invalid answers: 422 with the reason. |
| `Conductor.send` (main waiting) | The chat text | `None` (no new reply; main continues its waiting turn) | The text is used as `text` for every question. If the call settled in the meantime, the message is handled as a normal turn. |

## Implementation Phases

### Phase 1 - MVP

- [ ] Runtime: the `Questions` service and `ask_user` schema, the `before_tool` composition in the registry, app wiring, `awaiting_input` in `AgentHost.recover`, the Conductor chat-answer path, and the prompts.
- [ ] Backend: models, the two routes, and API tests.
- [ ] Web: types and client, the `QuestionCard`, status and attention wiring, and tests.
- [ ] Documentation: `roles.md`, `architecture.md`, and the backend README.

## Technical Decisions

1. **Decision**: Model a question as an `ask_user` tool call whose result stays pending, intercepted in `before_tool` and identified by its tool call id.
   - **Reason**: The question and answer already live in the session as the call and its result, so nothing new needs to be named or stored. `before_tool` is the hook `Approvals` uses, receives the call id, and its return becomes the tool result, so the answer goes only to the asking call. It needs no SDK change.
   - **Alternatives Considered**:
     - Wait inside the tool body. The body receives only arguments, not the call id, so it would need its own id (`qst-…`) and a separate question entity.
     - Answer by appending a `user` message. LLM APIs require a result for every tool call first, so this needs a fake result and an end-and-resume of the run, which breaks chains that await their agent's end.
     - Relay through main. This is what the issue rejects.
2. **Decision**: Hold pending calls in memory, with no new table, and use a distinct `awaiting_input` status.
   - **Reason**: A pending call is only meaningful while its agent waits in this process, and the transcript and event log already keep the question and answer. No table means no migration and no restart cleanup. A distinct status lets the UI show a question card rather than an approval card.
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
| A process restart while waiting leaves a tool call without a result in history. | Low | Medium | The in-memory map of pending calls starts empty, and `AgentHost.recover` (extended to `awaiting_input`) marks the agent `interrupted`, so the existing resume flow applies. A test covers it. |
| After a restart, replayed `question.asked` events have no matching `question.answered`. | Medium | Low | The web takes open cards from `GET /api/sessions/{id}/questions`, not from event replay, as it already does for approvals. A web state test covers it. |
| A race between the chat-answer path and a card answer. | Low | Low | `answer` pops the call from the pending map only once, on the event loop. The loser gets `False` or 404, and the chat text then runs as a normal turn. |
| The web misses a status branch and shows `awaiting_input` as unknown. | Medium | Low | Add the status to the `AgentStatus` type so TypeScript flags every exhaustive map, plus state and component tests. |
| A parallel `ask_user` call alongside other tool calls in one LLM turn. | Low | Low | Each call has its own tool call id and future. They are answered independently. |
| The user takes long to answer and the provider's prompt cache expires. | Medium | Low | Only cost and latency of the next LLM request rise once; nothing times out, because no stream is open while waiting. Accepted. |

