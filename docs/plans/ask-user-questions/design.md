# Design Document: Ask-user questions for planning agents

**Spec**: `./spec.md`
**Status**: Complete
**Last Updated**: 2026-12-22

Primary issue: [VJyzCELERY/TINYCUA#217](https://github.com/VJyzCELERY/TINYCUA/issues/217)

Follow-up issue: [VJyzCELERY/TINYCUA#221](https://github.com/VJyzCELERY/TINYCUA/issues/221) (per-option notes, skip, and answer in chat)

## Overview

A question is not a separate entity. It is an `ask_user` tool call whose result is pending until the user sends an answer. The tool call's own id identifies it, its arguments are the questions, and its tool result is the answer. All three are already stored in the session (`messages`), so there is no new table and no new id.

A new runtime service, `Questions`, intercepts `ask_user` in the `before_tool` guard. That is the same hook `Approvals` uses, and the role builder already installs it for every role at `roles/registry.py:234`. For an `ask_user` call, the guard:

1. Validates the arguments.
2. Keeps the pending call in memory, keyed by the tool call id.
3. Publishes `question.asked` and sets the agent's status to the existing `pending`.
4. Awaits an `asyncio.Future` until the user sends an answer.
5. Sets the status back to `running` and returns the formatted answer. The SDK uses a non-`None` guard return as the tool result, so the answer reaches only the call that asked.

No new agent status is added. `pending` today only marks an agent between its row insert and `run.started`, and nothing reads it as "not started" beyond that insert and `AgentHost.recover`. Whether a `pending` agent needs the user is decided by whether it has a pending `ask_user` call, the same way the rail already counts pending approvals.

The registry gains an `ask_user` tool kind, which only the four planning roles list. That one place makes every chain, including replans, get the tool automatically, and keeps it away from execution roles.

Each question is single-select by default and can be marked `multi_select`, as in Claude Code's question tool. Each option can carry the user's note, and the user's own answer is one more choice of every question. A whole call can instead be declined, or answered with one chat reply from the card.

The whole mechanism lives in `tinycua`. The SDK needs no change: it already passes each call with its id to `before_tool` and uses the return value as the result. The LLM provider sees nothing new. The streamed LLM call that produced `ask_user` has already finished, no stream stays open while the user thinks, and the answer arrives in the next LLM request as an ordinary tool result. The wait also holds no LLM gate slot, because `llm_slot` wraps only the LLM call and not tool execution, so other agents keep running.

`Conductor.send` checks, before it takes the session lock, whether main has a pending `ask_user` call. If it does, the chat text answers that call. This is needed because main's own turn holds the lock while it waits.

The backend adds two routes that mirror the approval routes. The web UI adds a question card and treats a `pending` agent with a pending `ask_user` call like `awaiting_approval` everywhere attention is computed.

## Architecture

### Components and Interactions

```text
agent (main / digester / analyzer / assessor)
  └─ LLM response contains tool call ask_user {id: call_id, arguments: {questions}}
       └─ SDK before_tool(ctx, call) ──► Questions.intercept(session, agent, call)
            │  validate arguments (invalid → return error result, nothing pending)
            │  pending[call_id] = {agent, questions, future}
            │  publish question.asked {call_id, questions}
            │  host.set_status(agent, "pending")
            │  await future ◄──────────────────────────────────┐
            │  host.set_status(agent, "running")               │
            └─ return formatted answer text = tool result      │
                                                               │
web QuestionCard ─► POST /api/questions/{call_id}/answer ─► Questions.answer | answer_text | decline
                                                               │  validate → pop pending[call_id]
                                                               │  publish question.answered
                                                               └─ future.set_result(text)

POST /api/sessions/{id}/messages ─► Conductor.send
   └─ main has a pending ask_user call? ─► Questions.answer_text(call_id, text); return
      (checked before the session lock, which main's waiting turn holds)

web status of an agent
   └─ status == "pending" and a pending ask_user call has its agent_run_id? ─► "needs you"
      otherwise                                                           ─► existing mapping
```

The call counts as answered only when the user sends: an answer, a chat reply or a skip from the card, or for main a chat message sent through the API. The web UI hides its chat box while any question is open. Choosing options or typing in the card is a local draft and changes nothing on the server. An incomplete submit is rejected and the call stays pending. There is no timeout and no automatic answer.

The answer only resolves the future of the tool call that asked. Nothing is steered, queued, or relayed through a parent agent, so routing goes straight to the agent that asked.

The guard checks `ask_user` first and otherwise falls through to the approval guard. `ask_user` is not a gated tool, so it never asks for approval.

The `ask_user` tool body is never reached while the guard is installed. It returns `error: ask_user is handled by the runtime` so a misconfigured spec fails loudly instead of hanging.

Interrupts need no special handling. A user message interrupt-pauses running subagents at their next checkpoint. A pending `ask_user` call stays answerable, its agent pauses after the call returns, and `auto_resume` releases it. A pending tool approval already behaves this way.

Restarts need no special handling either. `AgentHost.recover` already marks `pending`, `running`, and `paused` agents `interrupted`, so an agent waiting on a question at a restart is covered without a change.

### Affected Components

| Component | Change Type | Notes |
|---|---|---|
| `tinycua/runtime/questions.py` | New | `Questions`: an in-memory map of pending `ask_user` calls keyed by tool call id, with `intercept`, `answer`, `answer_text`, `decline`, `pending_for`, and `list`, plus the `ask_user` tool definition (schema only). |
| `tinycua/roles/registry.py` | Modified | `ask_user` tool kind; added to the tool tuples of `main`, `information_digester`, `task_analyzer`, and `task_assessor`; `RoleContext.questions`; the `before_tool` built at line 234 tries `Questions.intercept` first, then the approval guard. |
| `tinycua/runtime/app.py` | Modified | Builds `Questions` and passes it into role contexts. |
| `tinycua/runtime/worker.py` | Modified | Passes `questions` into `RoleContext` (`contexts`). |
| `tinycua/runtime/conductor.py` | Modified | `send` answers main's pending `ask_user` call before taking the lock. |
| `tinycua/roles/prompts/{main,information_digester,task_analyzer,task_assessor}.md` | Modified | When and how to use `ask_user`, including when to mark a question `multi_select`; the Digester's `NEEDS_INPUT` guidance points to `ask_user`. |
| `tinycua/docs/roles.md`, `docs/architecture.md` | Modified | Tool-kind row, role table, that a waiting agent is `pending` with a pending `ask_user` call, events, and that a question is a pending `ask_user` tool call. |
| `tinycua-backend/tinycua_backend/app.py`, `models.py` | Modified | `GET /api/sessions/{id}/questions`, `POST /api/questions/{call_id}/answer`, and the `AnswerIn` model. |
| `tinycua-backend/README.md` | Modified | API list. |
| `tinycua-web/src/api/{types,client}.ts` | Modified | `PendingQuestion` type (with `multi_select` per question) and the client calls. `AgentStatus` is unchanged. |
| `tinycua-web/src/components/chat/QuestionCard.tsx` | New | Card with a radio group for single-select questions, a checkbox group for multi-select questions, a note per option, the own answer as a last option, a chat box for a free reply, and send, answer-in-chat and skip actions. |
| `tinycua-web/src/components/chat/{ChatView,AgentConversation}.tsx` | Modified | Render pending cards for the shown agent or session. `ChatView` hides the chat box while any question is open and keeps Stop available. |
| `tinycua-web/src/state/{session,workers,away}.ts`, `components/{StatusMark,statusGroups}.ts(x)`, `components/rail/SessionRail.tsx`, `hooks/notifications.ts` | Modified | A `pending` agent with a pending `ask_user` call is shown and grouped as "needs you"; pending questions count toward attention and the away summary. A `pending` agent without one keeps today's "Pending" mark. |
| `tinycua/runtime/agents.py` | Unchanged | `recover` already covers `pending`. |
| `tinycua-sdk` | Unchanged | Existing `before_tool` contract is enough. |

## Data Model

| Entity or Schema | Change | Migration / Compatibility |
|---|---|---|
| Pending `ask_user` call (in memory) | New, not persisted. Keyed by the tool call id the SDK already assigns. Holds `session_id`, `agent_run_id`, the validated `questions` (list of `{question, multi_select, options:[{label, description?}]}`), `created_at`, and the `Future` the guard awaits. Removed when answered or cancelled. | No schema change and no migration. A restart empties it, which matches the agents: they become `interrupted` and nothing waits any more. |
| Question and answer | No new storage. The question is the `ask_user` tool call's arguments and the answer is its tool result, both in `messages`; `question.asked` and `question.answered` are persisted in `events`. | Existing tables, unchanged. |
| `agent_runs.status` | No new value. A waiting agent uses the existing `pending`. | No migration. `pending` is already in `AgentHost.recover`'s list and not in `TERMINAL`. |
| Events | New `question.asked {call_id, questions}` and `question.answered {call_id, status, answers?, reply?}`, where `status` is `answered`, `declined` or `cancelled` | Additive. Older clients ignore unknown event types. |

## API / Interface Contracts

| Interface | Input | Output | Failure Behavior |
|---|---|---|---|
| Tool `ask_user` (schema) | `questions`: 1 to 4 items of `{question: str ≤ 500, multi_select: bool = false, options: 2 to 4 items of {label: str ≤ 80, description?: str ≤ 200}}`. Labels must be unique within a question. | Tool result text, one block per question: `Q<n>: <question>`, then `A: ` and the chosen labels in option order joined by `, `, each followed by ` (note: <note>)` if it has one. An own answer alone is `A: <text>`; after options it is added as `own answer: <text>`. A chat reply is `The user answered in chat instead of choosing options:` and the reply. A declined call says that the user declined and that the agent should go on with its best judgment and not ask again. | See `Questions.intercept`. |
| `Questions.intercept(session_id, agent_id, call)` | The SDK `call` `{id, name, arguments}`. | `None` for any tool other than `ask_user`. For `ask_user`, the answer text once the user sends it. | Invalid arguments: returns `error: <reason>`, nothing pending, and the run continues. Cancelled run: pops the pending call, publishes `question.answered` with status `cancelled`, and re-raises `CancelledError`. A duplicate pending call id is rejected with an error result. |
| `Questions.answer(call_id, answers)` | `answers`: one `{choices?, notes?, text?}` per question. `choices` is a list of distinct 0-based indexes, `notes` maps chosen indexes to text, and `text` is the own answer. Each text is ≤ 4000 characters after strip. | `True` when the call's result is set. | Not pending: `False`. Wrong count, out-of-range or repeated index, more than one index on a question that is not `multi_select`, a note on an unchosen option, choices with text on a question that is not `multi_select`, or a question with neither choices nor text: `AnswerError`, and the call stays pending. |
| `Questions.answer_text(call_id, text)` | One chat reply to the whole call, ≤ 4000 characters. | `True` when the call's result is set. | Not pending: `False`. Blank or too long: `AnswerError`, and the call stays pending. |
| `Questions.decline(call_id)` | None | `True` when the call's result is set to the declined text; the run goes on. | Not pending: `False`. |
| `GET /api/sessions/{id}/questions` | None | The session's pending `ask_user` calls: a list of `{call_id, agent_run_id, questions, created_at}`, oldest first. The web uses this, not event replay, as the source of truth for open cards and for which `pending` agents need the user. | Unknown session: 404. |
| `POST /api/questions/{call_id}/answer` | Exactly one of `{answers: [{choices, notes, text}]}`, `{reply: str}`, or `{declined: true}` | `{call_id, status: "answered" \| "declined", ...}` with the body that was sent | Not pending (unknown, already answered, or cancelled): 404 `not_found`. Invalid answers: 422 with the reason. |
| `Conductor.send` (main waiting) | The chat text | `None` (no new reply; main continues its waiting turn) | The text is the chat reply to the whole call (`Questions.answer_text`). If the call settled in the meantime, the message is handled as a normal turn. |

## Implementation Phases

### Phase 1 - MVP

- [ ] Runtime: the `Questions` service and `ask_user` schema with `multi_select`, the `before_tool` composition in the registry, app wiring, the `pending`/`running` status changes, the Conductor chat-answer path, and the prompts.
- [ ] Backend: models, the two routes, and API tests.
- [ ] Web: types and client, the `QuestionCard` with single- and multi-select groups, "needs you" derived from pending questions, attention wiring, and tests.
- [ ] Documentation: `roles.md`, `architecture.md`, and the backend README.

## Technical Decisions

1. **Decision**: Model a question as an `ask_user` tool call whose result stays pending, intercepted in `before_tool` and identified by its tool call id.
   - **Reason**: The question and answer already live in the session as the call and its result, so nothing new needs to be named or stored. `before_tool` is the hook `Approvals` uses, receives the call id, and its return becomes the tool result, so the answer goes only to the asking call. It needs no SDK change.
   - **Alternatives Considered**:
     - Wait inside the tool body. The body receives only arguments, not the call id, so it would need its own id (`qst-…`) and a separate question entity.
     - Answer by appending a `user` message. LLM APIs require a result for every tool call first, so this needs a fake result and an end-and-resume of the run, which breaks chains that await their agent's end.
     - Relay through main. This is what the issue rejects.
2. **Decision**: Hold pending calls in memory, with no new table, and put a waiting agent in the existing `pending` status. "Needs you" is derived from the agent having a pending `ask_user` call.
   - **Reason**: A pending call is only meaningful while its agent waits in this process, and the transcript and event log already keep the question and answer. No table means no migration and no restart cleanup. Reusing `pending` keeps the status set unchanged: `recover` already covers it, `AgentStatus` and every status map stay as they are, and nothing in the runtime reads `pending` as "not started" beyond the row insert. The web already decides attention for approvals from the pending list, so deciding it for questions the same way is consistent.
   - **Alternatives Considered**:
     - A new `awaiting_input` status. It would mirror `awaiting_approval`, but adds one more status to `recover`, the `AgentStatus` type, and every web status map for a state the pending-questions list already identifies.
     - Reuse `paused`. `resume` and `release` would not unblock the agent, which waits on an answer rather than at a checkpoint, and steering messages would promise delivery "when it resumes".
     - Keep `running`. The agent would look busy while it actually waits on the user.
     - A `questions` table like `approvals`. It adds a migration and restart cleanup for history that is already stored elsewhere.
     - Reusing `approvals` with a special `tool_name`. This mixes two meanings and complicates both UIs.
3. **Decision**: Grant `ask_user` through a registry tool kind on the four roles.
   - **Reason**: There is one source of truth. Replan chains and both session modes get it with no special cases, and execution roles cannot get it.
   - **Alternatives Considered**: Add it in `spec_for` per chain. That scatters the rule, and it is easy to miss a replan or main.
4. **Decision**: Allow 1 to 4 questions, each with 2 to 4 options, an optional `multi_select` flag, and an always-present own answer.
   - **Reason**: The issue asks for questions like Claude Code's question tool, which supports multi-select per question. Planning questions such as "which of these should the plan cover" need several options at once; with single-select only, the agent would have to split them into several questions or parse unvalidated free text. The cost is one flag, a list of choices instead of one, and a checkbox group in the card.
   - **Alternatives Considered**: Single-select only, which does not match the tool the issue names. One question per call, which forces several round trips for related questions.
5. **Decision**: Answer main's pending question from a chat message before taking the session lock.
   - **Reason**: Main's waiting turn holds the lock, so a normal turn would deadlock until the card is used.
   - **Alternatives Considered**: Card only, with messages queued (the composer looks stuck). A message that cancels the question (this loses the user's intent).
6. **Decision**: Attach notes to options, and make the own answer a choice of its own.
   - **Reason**: One text field per question mixed two meanings, so the agent could not tell a note from an answer or which option a note was about.
   - **Alternatives Considered**: One note per question, which loses the option it belongs to.
7. **Decision**: "Answer in chat" opens a chat box on the card, and its text is the result of the asking call.
   - **Reason**: Several agents can wait at once, and the main chat box talks to main. A box on the card reaches exactly the agent that asked, without stopping it.
   - **Alternatives Considered**: End the asking agent's turn and let the next chat message be the answer. For a subagent this breaks the chain that awaits it, and main would have to guess whether a message answers the question and relay it.
8. **Decision**: Skipping ends the call with a result that says the user declined.
   - **Reason**: The agent learns at once that no answer will come and goes on. Cancelling the call would stop its run.
   - **Alternatives Considered**: Skip single questions of a call. The user can already do this in their own words.

9. **Decision**: Hide the web chat box while any agent's question is open, and keep the chat-answer path in `Conductor.send`.
   - **Reason**: One box with two meanings misleads: a message answered main's whole call and dropped the card's draft, but for a subagent's question it went to main and left the question open. The box is hidden rather than unmounted, so its draft and attachments stay. The backend path still prevents the deadlock of decision 5 for other clients and for a message already on its way.
   - **Alternatives Considered**: Disable the box, which still shows a second place to type. Hide it only for main's questions, which leaves the subagent case. The cost is that the user cannot message main while a subagent waits; Skip and Stop remain available.

## Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Agents over-ask and slow planning. | Medium | Medium | The prompts limit `ask_user` to real ambiguities that change the plan, and a manual check is part of verification. |
| A process restart while waiting leaves a tool call without a result in history. | Low | Medium | The in-memory map of pending calls starts empty, and `AgentHost.recover` already marks `pending` agents `interrupted`, so the existing resume flow applies. A test covers it. |
| After a restart, replayed `question.asked` events have no matching `question.answered`. | Medium | Low | The web takes open cards from `GET /api/sessions/{id}/questions`, not from event replay, as it already does for approvals. A web state test covers it. |
| A race between the chat-answer path and a card answer. | Low | Low | `answer` pops the call from the pending map only once, on the event loop. The loser gets `False` or 404, and the chat text then runs as a normal turn. |
| The web shows a waiting agent as a not-yet-started "Pending" agent, or the reverse. | Medium | Low | One web helper decides the shown status from the agent's status and the pending-questions list, and every status, grouping, and attention site uses it. State and component tests cover a `pending` agent with and without a pending call. |
| Code later treats `pending` as "not started" and misses waiting agents. | Low | Medium | `roles.md` and `architecture.md` document both meanings of `pending`; the runtime test for the question cycle asserts the status. |
| A parallel `ask_user` call alongside other tool calls in one LLM turn. | Low | Low | Each call has its own tool call id and future. They are answered independently. |
| The user takes long to answer and the provider's prompt cache expires. | Medium | Low | Only cost and latency of the next LLM request rise once; nothing times out, because no stream is open while waiting. Accepted. |
