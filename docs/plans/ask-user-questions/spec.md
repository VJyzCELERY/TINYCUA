# Feature Specification: Ask-user questions for planning agents

**Status**: Complete
**Created**: 2026-12-17
**Last Updated**: 2026-12-22
**Subproject(s) Affected**: `src/tinycua`, `src/tinycua-backend`, `src/tinycua-web`
**Primary Issue**: [VJyzCELERY/TINYCUA#217](https://github.com/VJyzCELERY/TINYCUA/issues/217)
**Follow-up Issue**: [VJyzCELERY/TINYCUA#221](https://github.com/VJyzCELERY/TINYCUA/issues/221) (per-option notes, skip, and answer in chat), [VJyzCELERY/TINYCUA#224](https://github.com/VJyzCELERY/TINYCUA/issues/224) (chat box hidden while a question is open)

## Problem Statement

- **Goals**:
  - Planning-stage agents can ask the user structured questions while they explore and plan, as Claude Code's question tool does, including questions where several options may be chosen.
  - The agent that asked is the only one that receives the answer.
  - Execution stays fully autonomous.
- **Gaps**:
  - Today the only path to user input is for the Information Digester to end its worker with a `NEEDS_INPUT` report. Main relays the question, and the answer resumes the whole worker as a new instruction.
  - A Task Analyzer or Task Assessor in a running plan chain cannot reach the user at all.
  - Because asking is so costly, agents guess instead.
- **Non-Goals**:
  - The plan-approval gate before `execute_task`. It is a follow-up issue that will reuse this question form.
  - Questions from the Task Executor, Result Reviewer, or Fact Finder.
  - A consult channel from execution agents back to the Information Digester.
  - A new agent status for waiting on a question.
  - Question timeouts.
- **Constraints**:
  - No change to how agents delegate, chain, or report.
  - A question waits like a pending tool approval does today: same blocking, cancellation, and restart behaviour.
  - The question card must be keyboard-accessible.
  - Answers are untrusted input and are validated at the API boundary.

## User Scenarios & Testing

### Primary Scenario

The user asks for a change that can be done in two reasonable ways. During planning, the Task Analyzer calls `ask_user` with one question and three options. The session shows a "needs you" mark, and a question card appears with the three options and a field for the user's own answer. The user picks an option, adds a note to it, and submits. The Task Analyzer receives the answer as its tool result and finishes the plan. Main gets no turn, and the Information Digester sees only the finished plan.

### Acceptance Scenarios

1. **Given** a running Information Digester, Task Analyzer, Task Assessor, or main agent, **When** it calls `ask_user` with valid questions, **Then** the agent's status becomes `pending`, the session lists one pending `ask_user` call for it, and the agent is shown as needing the user.
2. **Given** a pending `ask_user` call, **When** the user answers every question (options, their own answer, or on a multi-select question both), **Then** the asking agent receives all answers as that call's result, the call is no longer pending, and the agent's status returns to `running`.
3. **Given** a subagent's pending question, **When** it is answered, **Then** main gets no turn, and neither main's transcript nor any other agent's transcript contains the answer.
4. **Given** main is waiting on its own question, **When** a client sends a chat message through the API, **Then** that message becomes one chat reply to the whole call, the card closes, and no new main turn starts for that message.
5. **Given** a Task Analyzer or Task Assessor running in a replan chain started by `execute_task`, **When** it calls `ask_user`, **Then** the question is asked as in a `draft_tasks` chain.
6. **Given** a session in `yolo` mode, **When** a planning agent calls `ask_user`, **Then** the question is asked as in `ask` mode.
7. **Given** a Task Executor, Result Reviewer, or Fact Finder, **When** its tools are listed, **Then** `ask_user` is not among them.
8. **Given** a pending `ask_user` call with a multi-select question, **When** the user chooses two of its options and submits, **Then** the asking agent's result names both chosen option labels for that question.
9. **Given** an agent that is `pending` because it has not started yet, **When** the session is shown, **Then** it is shown as not started, not as needing the user.
10. **Given** a pending `ask_user` call, **When** the user adds a note to an option, **Then** that option is chosen and the asking agent's result shows the note next to that option's label only.
11. **Given** a pending `ask_user` call, **When** the user skips it, **Then** the asking agent's result says the user declined to answer, the agent goes on without being stopped, and the card closes.
12. **Given** a subagent's pending `ask_user` call, **When** the user chooses to answer in chat and sends a reply in the card's chat box, **Then** that reply is the result of the subagent's call and main gets no turn.
13. **Given** the web chat box holds an unsent draft, **When** any agent in the session asks a question, **Then** the chat box is hidden until every question in the session is closed, and it returns with the draft.

### Edge Cases

- An invalid call returns `error: ...` to the agent and the run goes on; nothing is stored or shown. Invalid means:
  - 0 or more than 4 questions;
  - a blank question;
  - fewer than 2 or more than 4 options;
  - a blank or duplicate option label;
  - a field over its length limit.
- An answer that leaves a question with neither a chosen option nor non-blank text is rejected, and the `ask_user` call stays pending.
- A note on an option that is not chosen, an option together with an own answer on a single-select question, or a blank or over-long chat reply is rejected, and the `ask_user` call stays pending.
- An option index out of range, a repeated option index, more than one option for a single-select question, or a wrong number of answers is rejected, and the `ask_user` call stays pending.
- Answering a `ask_user` call that is unknown, already answered, or cancelled is rejected as not found.
- Cancelling the asking agent or its worker cancels its pending questions, and the card closes.
- A rewind that stops the asking agent cancels its pending questions.
- No `ask_user` call survives a process restart. Agents that were waiting on a question are `pending`, so they are marked interrupted like other agents left active.
- Several agents in one session can each have a pending `ask_user` call at the same time, and each answer reaches only its own agent.
- An agent paused by a user message while it waits keeps its card answerable. It pauses once the answer arrives and resumes with the other interrupted agents.

## Requirements

### Functional Requirements

- **FR-001**: The main agent, Information Digester, Task Analyzer, and Task Assessor have an `ask_user` tool in every session mode and in every chain they run in, including replan chains. No other role has it.
- **FR-002**: One `ask_user` call carries 1 to 4 questions. Each question has non-blank text, 2 to 4 options, and says whether several options may be chosen (multi-select) or only one (single-select, the default). Each option has a non-blank, unique label and an optional description. Length limits apply to each text field.
- **FR-003**: A valid call stays pending as a tool call waiting for its result, identified by its own tool call id, for as long as the agent waits. It is announced to clients and puts the agent in the existing `pending` status until it is answered or cancelled. No new agent status is added. No separate question record or table exists: the call's arguments are the questions and its result is the answer, both kept in the asking agent's transcript, and the announcements are kept in the session's event log.
- **FR-003a**: A pending call counts as answered only when the user sends an answer, sends a chat reply, or skips: from the card, or for main also with a chat message sent through the API. Selecting options or typing without sending changes nothing. There is no timeout and no automatic answer.
- **FR-004**: An answer gives, for each question, chosen options or the user's own answer. A single-select question takes exactly one of them: one option or the own answer. A multi-select question takes one or more distinct options, the own answer, or both. Each chosen option may carry its own note; there is no note for a question as a whole.
- **FR-004a**: The user can skip a call instead of answering. The result tells the asking agent that the user declined to answer and that it should go on with its best judgment and not ask again. Skipping covers every question of the call and does not stop the agent.
- **FR-004b**: The user can answer a call in chat instead of choosing options: one free reply, written in a chat box on the card, that is the result of the whole call. It goes to the agent that asked, whichever agent that is, and not through main.
- **FR-005**: The asking agent receives the answer as the result of its own `ask_user` call. The result is text that names each question with its chosen option labels, the note on each, and the own answer; or the chat reply; or that the user declined. The answer reaches no other agent and starts no main turn.
- **FR-006**: An invalid call returns an `error:` result and registers nothing.
- **FR-007**: A user chat message sent while main has a pending `ask_user` call answers that call with the message as its chat reply. It does not start a new main turn. The web UI does not offer this path (FR-011a); it covers other API clients and a message already on its way when the question opens.
- **FR-008**: Cancelling the asking agent ends its pending call as cancelled and announces it. This covers a direct cancel, a worker cancel, and a rewind. The agent's call ends with the run, as a cancelled tool approval does.
- **FR-009**: When the runtime opens, agents left waiting on a question are marked interrupted, like other agents left active. No `ask_user` call is pending after a restart.
- **FR-010**: The backend API lists a session's pending `ask_user` calls. It accepts an answer, a chat reply, or a refusal to answer for one pending `ask_user` call. It reports a `ask_user` call that is not pending (unknown, answered, or cancelled) and invalid input with distinct errors.
- **FR-011**: The web UI shows each pending `ask_user` call as a card with:
  - each question with its options, chosen as one option for a single-select question and as any number of options for a multi-select question;
  - an "add note" action on each option, which chooses the option and opens its note field;
  - the user's own answer as one more choice of each question, with the same one-choice or many-choice control as the options and a text field;
  - three actions: send the answer, answer in chat, and skip.

  The card is fully operable by keyboard. An agent with a pending `ask_user` call gets the same "needs you" status mark, attention notification, and away-summary entry as an agent waiting for approval. A `pending` agent without a pending `ask_user` call is still shown as not started.
- **FR-011a**: While any agent in the session has an open question, the web UI hides the main chat box, so the card is the only place to respond. An unsent draft is kept, queued messages wait, a failed message cannot be retried, running agents can still be stopped, and keyboard focus moves to the card and back.
- **FR-012**: The four planning roles' prompts tell them to use `ask_user` for real ambiguities instead of guessing or ending with `NEEDS_INPUT`, and to mark a question multi-select when several options may apply together.
- **FR-013**: The role and architecture documentation describes the tool, its use of the `pending` status, the events, and that a question is a pending `ask_user` tool call.

### Key Entities

- **Pending question**: one `ask_user` tool call whose result has not been sent yet, identified by its tool call id. It belongs to one session and one asking agent and holds 1 to 4 questions. It ends as answered (its result is the answers or the chat reply), declined, or cancelled. It is not a separate stored record.
- **Question**: text, 2 to 4 options, and whether it is single-select or multi-select. Each option has a label and an optional description.
- **Answer**: per question, chosen options, each with an optional note, and/or the user's own answer; exactly one of an option or the own answer for a single-select question. A whole call can instead end with one chat reply or as declined.
- **Waiting agent**: an agent with a pending `ask_user` call. Its status is the existing `pending`, which is not an end state; whether it needs the user is decided by its pending `ask_user` call, not by its status alone.

## Success Criteria

- [ ] Only the four planning roles list `ask_user`.
- [ ] An answered `ask_user` call reaches only the agent that asked, as its call's result, with no main turn.
- [ ] A chat message answers main's own pending `ask_user` call without a new main turn.
- [ ] The web chat box is hidden while any question is open and returns with its draft.
- [ ] Multi-select questions accept several distinct options, and single-select questions reject more than one.
- [ ] Every option can carry its own note, and the agent sees which option each note belongs to.
- [ ] Skipping tells the agent that the user declined, and the agent goes on.
- [ ] A chat reply from the card reaches the agent that asked.
- [ ] Cancel, rewind, and restart leave no `ask_user` call pending.
- [ ] The API rejects answers to `ask_user` calls that are not pending, and invalid answers, with distinct errors.
- [ ] The web card can be answered by keyboard, an agent with a pending `ask_user` call is marked as needing the user, and a not-yet-started `pending` agent is not.
- [ ] No new agent status is introduced.
- [ ] Prompts and documentation describe the new behaviour.

## Testing Plan

### Unit Tests

- Role tool lists: `ask_user` is present for the four planning roles and absent for the others.
- `ask_user` argument validation for each invalid shape, with nothing registered.
- Pending, answer, and result cycle: the status changes to `pending` and back to `running`, the published answer, and the exact result text for one option only, several options on a multi-select question, options with notes, and own answer only.
- Decline and chat reply: the result text, the published status, and that the run goes on.
- Answer validation: per-question emptiness, option range, repeated options, more than one option on a single-select question, an option with an own answer on a single-select question, notes on unchosen options, and answer count. A rejected answer leaves the call pending.
- Concurrent pending `ask_user` calls from two agents resolve independently.
- Cancelling the asking run cancels its call and removes it from the pending list; `recover` marks an agent left `pending` on a question as interrupted.
- Conductor: a chat message answers main's pending call and starts no turn.
- Conductor: a subagent's answer starts no main turn.

### Integration Tests

- Answered only on send: drafts change nothing, and the call stays pending until a valid submit.
- Backend API: list pending, answer success with single and multiple choices and notes, chat reply, decline, 404 for a `ask_user` call that is not pending, and 422 invalid.
- Web state: the `question.asked` and `question.answered` events update the pending list; a `pending` agent with a pending call is grouped as needing the user, and one without is not.
- Web component: the card renders single-select questions as one-choice groups and multi-select questions as many-choice groups, a note per option, the own answer, skip, the chat reply, and keyboard submission; submit is blocked until every question has an answer.
- Web chat view: the chat box is hidden for main's, a subagent's, and several open questions; the draft, queue, Stop, retry, and focus behave as in FR-011a.

### Manual Tests

- Start a worker on an ambiguous request in the web UI. Confirm the Task Analyzer or Information Digester asks through the card, and the run continues with the answer without a main turn.
- Ask main something ambiguous. Confirm the chat box is hidden, the card can be answered, and the chat box returns.
- Answer a multi-select question with two options and confirm the agent's tool result names both.
