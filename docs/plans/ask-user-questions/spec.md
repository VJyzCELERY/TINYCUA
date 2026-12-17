# Feature Specification: Ask-user questions for planning agents

**Status**: Complete
**Created**: 2026-12-17
**Last Updated**: 2026-12-17
**Subproject(s) Affected**: `src/tinycua`, `src/tinycua-backend`, `src/tinycua-web`
**Primary Issue**: [VJyzCELERY/TINYCUA#217](https://github.com/VJyzCELERY/TINYCUA/issues/217)

## Problem Statement

- **Goals**:
  - Planning-stage agents can ask the user structured questions while they explore and plan, as Claude Code does.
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
  - Multi-select options.
  - Question timeouts.
- **Constraints**:
  - No change to how agents delegate, chain, or report.
  - A question waits like a pending tool approval does today: same blocking, cancellation, and restart behaviour.
  - The question card must be keyboard-accessible.
  - Answers are untrusted input and are validated at the API boundary.

## User Scenarios & Testing

### Primary Scenario

The user asks for a change that can be done in two reasonable ways. During planning, the Task Analyzer calls `ask_user` with one question and three options. The session shows a "needs you" mark, and a question card appears with the three options and a free-text field. The user picks an option, adds a note, and submits. The Task Analyzer receives the answer as its tool result and finishes the plan. Main gets no turn, and the Information Digester sees only the finished plan.

### Acceptance Scenarios

1. **Given** a running Information Digester, Task Analyzer, Task Assessor, or main agent, **When** it calls `ask_user` with valid questions, **Then** the agent's status becomes the waiting-for-input status and the session lists one pending `ask_user` call for it.
2. **Given** a pending `ask_user` call, **When** the user answers every question (an option, free text, or both), **Then** the asking agent receives all answers as that call's result, the call is no longer pending, and the agent's status returns to running.
3. **Given** a subagent's pending question, **When** it is answered, **Then** main gets no turn, and neither main's transcript nor any other agent's transcript contains the answer.
4. **Given** main is waiting on its own question, **When** the user sends a normal chat message, **Then** that message becomes the free-text answer to every question in the call, the card closes, and no new main turn starts for that message.
5. **Given** a Task Analyzer or Task Assessor running in a replan chain started by `execute_task`, **When** it calls `ask_user`, **Then** the question is asked as in a `draft_tasks` chain.
6. **Given** a session in `yolo` mode, **When** a planning agent calls `ask_user`, **Then** the question is asked as in `ask` mode.
7. **Given** a Task Executor, Result Reviewer, or Fact Finder, **When** its tools are listed, **Then** `ask_user` is not among them.

### Edge Cases

- An invalid call returns `error: ...` to the agent and the run goes on; nothing is stored or shown. Invalid means:
  - 0 or more than 4 questions;
  - a blank question;
  - fewer than 2 or more than 4 options;
  - a blank or duplicate option label;
  - a field over its length limit.
- An answer that leaves a question with neither an option nor non-blank text is rejected, and the `ask_user` call stays pending.
- An option index out of range or a wrong number of answers is rejected, and the `ask_user` call stays pending.
- Answering a `ask_user` call that is unknown, already answered, or cancelled is rejected as not found.
- Cancelling the asking agent or its worker cancels its pending questions, and the card closes.
- A rewind that stops the asking agent cancels its pending questions.
- No `ask_user` call survives a process restart. Agents that were waiting for input are marked interrupted, like other agents left active.
- Several agents in one session can each have a pending `ask_user` call at the same time, and each answer reaches only its own agent.
- An agent paused by a user message while it waits keeps its card answerable. It pauses once the answer arrives and resumes with the other interrupted agents.

## Requirements

### Functional Requirements

- **FR-001**: The main agent, Information Digester, Task Analyzer, and Task Assessor have an `ask_user` tool in every session mode and in every chain they run in, including replan chains. No other role has it.
- **FR-002**: One `ask_user` call carries 1 to 4 questions. Each question has non-blank text and 2 to 4 single-select options. Each option has a non-blank, unique label and an optional description. Length limits apply to each text field.
- **FR-003**: A valid call stays pending as a tool call waiting for its result, identified by its own tool call id, for as long as the agent waits. It is announced to clients and puts the agent in a waiting-for-input status until it is answered or cancelled. No separate question record or table exists: the call's arguments are the questions and its result is the answer, both kept in the asking agent's transcript, and the announcements are kept in the session's event log.
- **FR-003a**: A pending call counts as answered only when the user sends an answer: the card's submit, or for main a chat message. Selecting options or typing without sending changes nothing. There is no timeout and no automatic answer.
- **FR-004**: An answer gives, for each question, a chosen option, free text, or both. Each question must have at least one of them.
- **FR-005**: The asking agent receives the answer as the result of its own `ask_user` call. The result is text that names each question with its chosen option label and/or free text. The answer reaches no other agent and starts no main turn.
- **FR-006**: An invalid call returns an `error:` result and registers nothing.
- **FR-007**: A user chat message sent while main has a pending `ask_user` call answers that call with the message as free text for every question. It does not start a new main turn.
- **FR-008**: Cancelling the asking agent ends its pending call as cancelled and announces it. This covers a direct cancel, a worker cancel, and a rewind. The agent's call ends with the run, as a cancelled tool approval does.
- **FR-009**: When the runtime opens, it marks agents left waiting for input as interrupted, like other agents left active. No `ask_user` call is pending after a restart.
- **FR-010**: The backend API lists a session's pending `ask_user` calls. It accepts an answer to one pending `ask_user` call. It reports a `ask_user` call that is not pending (unknown, answered, or cancelled) and invalid input with distinct errors.
- **FR-011**: The web UI shows each pending `ask_user` call as a card with:
  - each question with its options;
  - one free-text field per question;
  - one submit action.

  The card is fully operable by keyboard. A waiting-for-input agent gets the same "needs you" status mark, attention notification, and away-summary entry as an agent waiting for approval.
- **FR-012**: The four planning roles' prompts tell them to use `ask_user` for real ambiguities instead of guessing or ending with `NEEDS_INPUT`.
- **FR-013**: The role and architecture documentation describes the tool, the status, the events, and that a question is a pending `ask_user` tool call.

### Key Entities

- **Pending question**: one `ask_user` tool call whose result has not been sent yet, identified by its tool call id. It belongs to one session and one asking agent and holds 1 to 4 questions. It ends as answered (its result is the answers) or cancelled. It is not a separate stored record.
- **Question**: text plus 2 to 4 options. Each option has a label and an optional description.
- **Answer**: per question, an optional chosen option and optional free text; at least one is present.
- **Waiting-for-input status**: an agent status shown while the agent waits on its own pending `ask_user` call. Like the approval-wait status, it is not an end state.

## Success Criteria

- [ ] Only the four planning roles list `ask_user`.
- [ ] An answered `ask_user` call reaches only the agent that asked, as its call's result, with no main turn.
- [ ] A chat message answers main's own pending `ask_user` call without a new main turn.
- [ ] Cancel, rewind, and restart leave no `ask_user` call pending.
- [ ] The API rejects answers to `ask_user` calls that are not pending, and invalid answers, with distinct errors.
- [ ] The web card can be answered by keyboard, and a waiting-for-input agent is marked as needing the user.
- [ ] Prompts and documentation describe the new behaviour.

## Testing Plan

### Unit Tests

- Role tool lists: `ask_user` is present for the four planning roles and absent for the others.
- `ask_user` argument validation for each invalid shape, with nothing registered.
- Pending, answer, and result cycle: the status changes, the published answer, and the exact result text for an option only, text only, and both.
- Answer validation: per-question emptiness, option range, and answer count. A rejected answer leaves the call pending.
- Concurrent pending `ask_user` calls from two agents resolve independently.
- Cancelling the asking run cancels its call and removes it from the pending list; `recover` marks agents left waiting for input as interrupted.
- Conductor: a chat message answers main's pending call and starts no turn.
- Conductor: a subagent's answer starts no main turn.

### Integration Tests

- Answered only on send: drafts change nothing, and the call stays pending until a valid submit.
- Backend API: list pending, answer success, 404 for a `ask_user` call that is not pending, and 422 invalid.
- Web state: the `question.asked` and `question.answered` events update the pending list and the agent status mark.
- Web component: the card renders the questions and options, the free-text fields, and keyboard submission; submit is blocked until every question has an answer.

### Manual Tests

- Start a worker on an ambiguous request in the web UI. Confirm the Task Analyzer or Information Digester asks through the card, and the run continues with the answer without a main turn.
- Ask main something ambiguous. Confirm main's card can be answered from the card and, in a second session, from the chat box.

