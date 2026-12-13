# Feature Specification: TinyCUA Web UI Redesign

**Status**: Draft
**Created**: 2026-12-10
**Last Updated**: 2026-12-11
**Subproject(s) Affected**: `src/tinycua-web` only. Backend additions it depends on are specified only in `src/tinycua-backend/specs/ui-redesign-api/spec.md` (cited here as BE-FR-nnn) and listed under Backend Dependencies. The agent runtime (`src/tinycua`) and SDK (`src/tinycua-sdk`) are not changed by either spec.
**Primary Issue**: Tracked one slice at a time. The first Phase 1 slice (tokens, fonts, primitives, status marks, context bar) is the local bundle `local:web-ui-foundation`, promoted to a GitHub issue before any push or PR; later slices get their own issues.

## Problem Statement

- **Goals**:
  - Make the harness's decomposition legible at a glance: main agent → worker → goal (and its revisions) → task tree → subagent → tool call → file change / screen frame, all linked.
  - Put every intervention (approve, deny, pause, steer, resume, cancel, interrupt) one step from wherever the user is looking.
  - Serve both audiences equally: the solo developer supervising a live run, and the researcher reconstructing and comparing runs afterwards.
  - Replace the current neutral, generic look with the hybrid in `style.md` without losing any existing feature: LanguageGUI's chat surfaces combined with TinyCUA's own status marks, goal revisions and context bar ("Call Sheet & Revisions", see `design.md`).
  - Make the composer work like current chat products: attach files and images, and pick the model inside the message box.
- **Gaps** (current UI, `src/` at `0.2.0-beta.0`):
  - The live state of a run is spread across five side-panel tabs; there is no single summary of who is running, who needs the user, and who is stuck.
  - Agent status is a colour dot; it fails colour-blind users and reads poorly in dense trees.
  - Goal revisions (`goal_version`) are a label only; nothing shows *what* changed between versions.
  - Context-window pressure, the main failure mode of small models, is invisible except as raw token counts in Trace.
  - The Screen tab shows only the latest frame; no history, no per-agent timeline, no way to see what the agent saw at a step.
  - Trace has no search, filter, or jump-to-step; no way to compare two sessions.
  - First run is a blank screen; a user without a model profile hits a `no_model_profile` error only after sending a message.
  - Pending approvals are only visible in the chat scroll position where they occurred.
  - Nothing tells the user that a run needs them while the tab is in the background, and the session list does not show which sessions are waiting.
  - Feedback on a file change has to be retyped as a chat message, without the file and line it refers to.
  - Reasoning and tool detail are always shown at one level of detail; there is no quieter view for supervising and no fuller one for debugging.
  - There is no keyboard path to interrupt the main agent or switch work-panel views.
  - Some runtime behaviour is invisible in the UI. Every message the user sends pauses the session's running, unheld workers until the main turn ends. Messages sent during a turn wait silently behind it. Turns the main agent runs after a worker finishes look like replies to the user.
  - Recovery paths end in errors. A subagent stopped by a restart can only be resumed through its worker, but the UI offers a plain resume that returns `409`. Workers interrupted by a server restart have no prompt to resume them.
  - Approvals give the agent no feedback. Denial carries no reason, so a small model often retries the same call. Several pending approvals have no order or batch view. A decided card does not say how it was decided, and a denial by cancellation or restart looks like the user's own.
  - A failed send loses the draft, because the composer clears it before the server answers.
  - After a stream reconnect, text streamed before the drop is missing until the message completes. Tool results cut to 4,000 characters in the live view are not marked as cut.
  - Settings and profiles hide their effects: when a changed limit applies, which sessions lose their model when a profile is deleted, whether an API key is still stored, and whether a profile's model actually answers.
  - Returning to a long session gives no summary of what happened while away, and session totals (duration, tokens) appear nowhere outside a comparison.
- **Reference study**: `references.md` compares the Codex app and Claude Code desktop. FR-027 to FR-032 adopt the patterns from that study that need no backend change.
- **Non-Goals**:
  - Authentication, multi-user, remote hosting (the server stays loopback-only).
  - A native or mobile app; mobile web gets a usable read-and-approve layout only.
  - Any change to the TinyCUA agents: the runtime (`src/tinycua`), the SDK, agent roles, tools, prompts, compaction or agent behaviour.
  - Changing the HTTP/SSE contract within this redesign. API additions belong to the backend spec; this spec states only what the UI shows and how it behaves without them.
  - Comparing two sessions side by side (FR-016). Decided on 2026-12-11 to move it to a follow-up outside this redesign.
  - Marketing or landing pages.
  - Editing a gated tool call's arguments before approving it; the approval API only approves or denies.
  - Patterns from the reference study that need runtime or API work: chunk-level revert, per-tool "always allow" rules, a status question that does not pause workers, frame annotation, and live take-over of an agent's display.
  - Copying either reference product's look, names, icons or layout; the study informs interaction patterns only.
- **Constraints**:
  - React 19 + Vite + Tailwind 4 + TypeScript; tests in vitest; lint with oxlint. No new runtime dependency without review (rule 001).
  - Talks only to the documented REST + SSE API, plus the backend spec's additions once present. The UI must work with or without them, detecting them per response.
  - Fallbacks may only use the documented API and event payloads. They must not depend on undocumented internals such as tool names or tool result text.
  - Must stay responsive with 50+ agents and 10k+ trace messages in one session.
  - Keyboard-operable, visible focus, state never by colour alone, `prefers-reduced-motion` and `prefers-color-scheme` respected.

## User Scenarios & Testing

### Primary Scenario

A developer opens TinyCUA, sees that no model profile exists, and is walked straight into adding one (base URL, "Fetch models", vision flag). They create a session with a workdir and Ask mode, describe a job, turn on notifications, and switch to another tab. A browser notification tells them an approval is waiting; when they come back, the session rail badges the session and the call strip says "1 needs you · 3 running · 9 done". One click on "needs you" lands on the pending approval with the command and the requesting agent's task; they approve. They notice Worker 3fa1's goal is on revision 2 (pink band) and see, with margin asterisks, the two lines the Digester changed. A Task Executor row shows its context bar near full; they pause it, send a steering message, and resume. In Changes they see a wrong import in a file the executor just wrote, comment on that line, and the comment reaches the executor as a steering message with the file and line attached. The worker row above the composer shows each worker's goal summary throughout, so they never need to open the work panel just to check progress.

### Secondary Scenario (research)

A researcher opens a finished session, filters the trace to one worker's Task Executor, searches for `pytest`, jumps to the failing step, and sees the screen frame captured at that step. They export JSONL and read the session totals (duration, tokens, workers by outcome) from the Trace header.

### Acceptance Scenarios

1. **Given** no model profile exists, **When** the user opens the app, **Then** a first-run view explains what a profile is and opens the profile form; sessions cannot be messaged until one exists.
2. **Given** a running session with a pending approval, **When** the user is on any tab, **Then** the call strip shows a "needs you" count and activating it focuses the approval with Approve/Deny reachable by keyboard.
3. **Given** a worker whose goal is at version N > 0, **When** the user opens that worker, **Then** the goal shows its revision colour, a revision history, and markers on lines that differ from version N−1.
4. **Given** an agent's context usage passes 80% of the profile's `max_context`, **When** it is visible in any agent list, **Then** its context bar is marked as near-full with a text label, not colour alone.
5. **Given** a cancelled, failed, or interrupted agent, **When** it appears in any list, **Then** its status is distinguishable by mark shape and text with colour removed.
6. **Given** a trace of 10k messages, **When** the user searches or filters by agent/role/tool, **Then** results update within 200 ms and selecting a result scrolls to and highlights the step.
7. **Given** an agent that captured frames, **When** the user scrubs the Screen view's timeline, **Then** frames change in order, and each frame links to the step that captured it once the backend frame list (BE-FR-004) is available (before that, each frame shows its capture time).
8. **Given** the SSE stream drops, **When** it reconnects, **Then** the UI shows a reconnecting state and resumes from `Last-Event-ID` without duplicate items.
9. **Given** notifications are turned on and the tab is hidden, **When** an approval is requested, a worker finishes, or an agent fails in the open session, **Then** one browser notification names the session and the event, and activating it focuses the tab on that item.
10. **Given** two workers are running, **When** the user looks at the conversation, **Then** a worker row above the composer shows each worker's status mark, title and goal summary, with pause and resume on each.
11. **Given** a file change made by a live agent, **When** the user comments on one of its diff lines and sends, **Then** the agent receives `resume` with a message quoting the file, line and comment, and the comment shows as sent on that line.
12. **Given** the conversation detail is set to Normal, **When** an assistant turn with reasoning and tool calls arrives, **Then** reasoning is collapsed and tool calls show one line each; Verbose shows both expanded; the choice persists across reloads.
13. **Given** the session rail filter is set to "Needs you", **When** the list renders, **Then** only sessions with a pending approval are shown, each with its pending count as text.
14. **Given** the main agent's turn is running and no dialog, palette or menu is open, **When** the user presses Esc, **Then** the turn is interrupted; pressing `?` outside a text field opens the shortcut list.
15. **Given** two workers are running and one is held, **When** the user sends a message, **Then** the composer has already said that sending pauses running workers until the reply ends, the unheld worker shows "Paused for your message" (distinct from a user hold) during the turn, and the held worker stays held afterwards.
16. **Given** a main turn is running, **When** the user sends two more messages, **Then** both show as queued in order, either can be edited or removed, and each is sent only after the turn before it ends.
17. **Given** a worker finishes, **When** the main agent runs its report turn, **Then** the turn is labelled with that worker's title and outcome, and Stop and Esc interrupt it like any turn.
18. **Given** a Task Executor left `interrupted` by a server restart, **When** the user opens its row actions, **Then** the action reads "Resume worker <id>" and calls resume on its worker; the session also shows a banner offering to resume all interrupted workers, and nothing resumes until the user chooses.
19. **Given** a pending approval, **When** the user denies it with a reason, **Then** the denial is recorded and the requesting agent receives the reason as a steering message quoting the tool.
20. **Given** a pending approval, **When** the server restarts and the approval is settled as denied, **Then** the card says "Denied" without claiming the user denied it.
21. **Given** the server is unreachable, **When** the user sends a message, **Then** the draft and attachments stay in the composer with the error and a Retry action.
22. **Given** the user has been away while workers ran, **When** they return to the session, **Then** a "Since you were away" summary lists finished and failed workers, waiting approvals and new file changes, each linked.

### Edge Cases

- Deleting a project that still has sessions: refused with the count and a hint to move, archive or delete them first.
- Fork context longer than the new session's model can take: the oldest turns are dropped and the chip says "Earlier turns trimmed".
- A project whose workdir was removed from disk: the project row shows "Folder missing", and New session is disabled with the reason.
- A restored side-panel tab whose agent or file no longer exists: the tab stays with an "Agent no longer in this session" or "File no longer changed" note and a close action, never an error page.
- Panel expanded while an approval arrives: the call strip count updates and the approval opens the conversation (expansion is undone) so it can be answered.
- Session whose model profile was deleted: call strip shows "No model profile" with a fix action; composer disabled with the reason.
- Workdir rejected by the server: inline error in the New session form (existing behaviour kept).
- Agent ids and titles longer than the row: truncate with full text in tooltip and on focus.
- 0 workers, 1 worker, 40+ workers: agent list virtualises; empty state teaches what a worker is.
- Approval decided elsewhere (CLI) while visible: card updates to decided state; a `409` shows "Already decided" inline.
- Revert conflict (`409`): inline explanation on the change, diff stays visible.
- Frame fetch `404` before first capture: Screen view explains that the agent has not captured its display yet.
- Frame image removed by retention (listed as unavailable, or its image returns `404`): the filmstrip keeps its slot with a "pruned" placeholder, and the step link (when known) still works.
- Backend fields absent (older server): every view runs on its fallback with no error; the switch happens per response, not per release.
- Very long tool arguments while streaming: tail-only preview (existing 2,000-character rule kept).
- Reduced motion: live indicators stop animating and use static marks.
- Notification permission denied or unsupported by the browser: the setting shows why it is off; no prompt is shown again unless the user asks.
- Tab visible when an event arrives: no browser notification; the in-app call strip and rail already show it.
- Several events in a burst: notifications are grouped per session so the user gets one, not dozens.
- Comment on a change whose agent has ended (or a change with no agent): the comment is not sent to that agent; the composer is prefilled with the quoted file, line and comment for the main agent instead, and nothing is sent until the user presses Send.
- Control `409` while sending a diff comment (the agent ended meanwhile): the comment stays as a draft with "Agent already ended" and the same main-agent prefill offer.
- No running workers: the worker row is hidden; it never shows an empty frame.
- Esc while typing in the composer with a dialog or the palette open: Esc closes the overlay only and never interrupts.
- `?` or a digit key typed into a text field is ordinary text and never triggers a shortcut.
- Interrupting a turn while messages are queued: the queued messages stay queued and are sent in order once the interrupt settles; the user can remove them first.
- Leaving or reloading the page with queued messages: the queue is lost with the page, so the browser's leave-page warning is shown while it is not empty.
- Deny reason for an agent that ended meanwhile (`409` on the steer): the denial stands, and the reason is offered as a composer prefill for the main agent, as in FR-029.
- Deny reason for a held agent: delivering the reason also releases the hold, so the reason field says so before sending.
- Switching to YOLO with pending approvals: they stay pending and still need a decision; the confirmation says how many.
- Reconnect while no turn was streaming: no partial-output notice is shown.
- A tool result exactly at the live-view cut: marked as possibly cut, and the full result is loaded from the agent's messages on expand.
- Returning to a session with nothing new since it was last seen: no away summary.
- A live update arrives for the row that has keyboard focus: focus and scroll position stay on that row.

## Requirements

### Functional Requirements

Run supervision

- **FR-001**: The header ("call strip") MUST show, for the open session: title, model profile and Ask/YOLO mode as read-only labels (the mode label opens the settings overlay, and YOLO is marked with a warning), and live counts of agents by status group (needs you, running, paused/held, done, failed/cancelled/interrupted).
- **FR-002**: Each status count in FR-001 MUST be activatable and MUST filter or focus the corresponding agents.
- **FR-003**: Every agent status MUST render as a distinct printed mark plus text: pending (hairline ring), running (half-filled), awaiting approval (filled, action colour), paused/held (ring with bar), done (filled), failed (cross), cancelled (struck through), interrupted (broken ring).
- **FR-004**: The Agents view MUST present the agent tree as a table: agent (role + short id, indented by depth), status, context usage, current task, and row actions (pause, resume with message, cancel).
- **FR-005**: Each agent row MUST show context usage as a fixed-length bar relative to the profile's `max_context`, with a text value on hover/focus and a near-full state at ≥80%. *Backend*: BE-FR-009 to BE-FR-011. Until they are present, the bar uses the `input_tokens` of the agent's latest `llm.usage` event (the stream replays them from the session start) against the session profile's `max_context`, and shows "unknown" when no usage has been reported.
- **FR-006**: Pending approvals MUST be reachable from anywhere via the call strip and a keyboard shortcut, in addition to their inline place in chat.
- **FR-007**: Pause, resume-with-message, cancel, and interrupt MUST be available from the agent row, the agent's trace header, and (for the main agent) the composer.
- **FR-008**: A worker's goal MUST display its current version banded in that version's revision colour, a list of prior versions, and margin markers on lines changed from the previous version. *Backend*: BE-FR-001 to BE-FR-003. Until they are present, prior texts come from a cache of the goals seen while the page is open, and revisions made before that show without line markers.
- **FR-009**: Ended agents (done, failed, cancelled) MUST visually recede (reduced contrast) without losing legibility.

Screen / CUA

- **FR-010**: The Screen view MUST show the selected agent's latest frame large, with an agent picker limited to agents that have frames.
- **FR-011**: The Screen view MUST offer a frame timeline (filmstrip) per agent; selecting a frame shows it and links to the trace step that captured it. *Backend*: BE-FR-004 to BE-FR-008. Until they are present, the timeline is built from `screen.frame` events (the stream replays them from the session start), each frame shows its capture time without a step link (the messages API has no timestamps to match on, and the frame id in tool output is not a documented contract), and a pruned image shows the placeholder from its `404`.
- **FR-012**: The Screen view MUST support a pop-out/expanded mode that fills the work area, with the agent's live status and pending approval visible.

Trace and debugging

- **FR-013**: Trace MUST support filtering by agent, role, message kind (user, assistant, reasoning, tool call, tool result), and tool name, and free-text search with next/previous result.
- **FR-014**: Trace MUST show per-step token usage and a running total per agent, with a cumulative context curve.
- **FR-015**: Every trace step that produced a file change or screen frame MUST link to it, and the Changes and Screen views MUST link back.
- **FR-016**: Moved to a follow-up outside this redesign (decided 2026-12-11): comparing two sessions side by side. Kept as a number so later references stay stable.
- **FR-017**: JSON and JSONL export MUST remain available from the trace and session menu.

Onboarding and settings

- **FR-018**: With no model profile, the app MUST show a first-run view that leads to creating one and to a first session.
- **FR-019**: Empty states (no sessions, no workers, no changes, no frames, no facts) MUST each say what the thing is and how it will appear.
- **FR-020**: Settings MUST be a full page with sections (Session, Model profiles, Limits, Web access, Storage, Notifications), replacing the modal, and keep every current setting. Session MUST hold the open session's approval mode (Ask/YOLO) and title, the workdir as read-only, and the defaults for new sessions (profile and approval mode). The same Session section MUST open as an overlay from the call strip without leaving the conversation, and switching a session to YOLO MUST ask for confirmation. The approval-mode control MUST NOT appear in the composer.
- **FR-021**: New session MUST validate workdir inline (existing server errors) and default the profile to the last used.

Shell and cross-cutting

- **FR-022**: Layout MUST be: session rail (collapsible), call strip, main-agent conversation, and a resizable side panel that shows one focused view at a time (FR-035). Panel width MUST persist.
- **FR-023**: A command palette (Cmd/Ctrl+K) MUST reach sessions, agents (by id or title), views, and actions (new session, approve next, interrupt).
- **FR-024**: The UI MUST support light and dark themes from one token set, following the system until toggled (existing behaviour).
- **FR-025**: Below 900 px wide, the work panel MUST become a full-screen sheet; below 600 px the app MUST still allow reading chat, approving, and pausing.
- **FR-026**: SSE connection state (live, reconnecting, offline) MUST be visible in the call strip.

Attention and steering (from the reference study, `references.md`)

- **FR-027**: Users MUST be able to opt in to browser notifications, off by default, from Settings. When on and the tab is hidden, the app MUST notify on `approval.requested`, `worker.finished`, and an agent reaching `failed` in the open session, grouping bursts to at most one notification per session per 10 seconds. Activating a notification MUST focus the tab on the item.
- **FR-028**: While at least one worker is running, paused or held, a worker row above the composer MUST list each such worker with its status mark, title and goal summary, and offer pause and resume using the same controls as FR-007.
- **FR-029**: The Changes view MUST let the user comment on a diff line. Sending MUST call `resume` with a message quoting the path, line and comment on the change's agent when that agent is live; otherwise it MUST prefill the composer for the main agent with the same quote and send nothing on its own.
- **FR-030**: The conversation MUST offer a detail setting (Normal, Reasoning, Verbose) that controls how reasoning and tool calls are expanded, persisted per browser. Trace filters (FR-013) are unaffected.
- **FR-031**: The session rail MUST offer a filter (All, Needs you, Live, Ended, Archived) and show each session's pending-approval count as text when it is above zero.
- **FR-032**: A shortcut list MUST open with `?` outside text fields. Esc MUST interrupt a running main turn when no dialog, palette or menu is open, digit keys 1–5 MUST open or focus the Agents, Tasks, Trace, Changes and Screen tab outside text fields, and every shortcut MUST also be reachable from the command palette (FR-023).

Composer (LanguageGUI prompt box; user request 2026-12-11)

- **FR-033**: The composer MUST let the user attach files and images by an attach button, drag and drop onto the composer, and pasting an image. Each attachment MUST show as a chip with name, size, upload progress and failure with retry. Hovering or keyboard-focusing a chip MUST reveal a remove (×) button, always visible on touch screens, and the chip MUST also offer Remove from a context menu and the Delete key. Removing a chip before sending MUST take it out of the message, cancel its upload if still running, and delete its stored file (*Backend*: BE-FR-029); if that delete fails, the chip is still removed and the user is told the file remains in the session folder. Chips in a sent message MUST NOT offer remove. Each file MUST be uploaded through the backend attachment upload (*Backend*: BE-FR-014 to BE-FR-018), which returns the path the agent can open. On send, the message text MUST end with an "Attached:" list of those returned paths. Send MUST wait until every upload is ready. An image attached on a profile without vision MUST show a warning. When the server lacks the endpoint, the attach button MUST be hidden with a stated reason.
- **FR-034**: The composer card MUST include a model picker listing the model profiles (name, model, vision, `max_context`) and a link to manage profiles. Choosing one MUST update the session's model profile and state that it applies from the next turn while running agents keep their model.

Side panel (Codex-style; user request 2026-12-11)

- **FR-035**: The side panel MUST show views as closable tabs in a tab strip, one view visible at a time. A view kind is Agents, Tasks, Trace, Changes or Screen, and a tab MAY be scoped to one agent (Trace, Screen) or one changed file (Changes). Opening something that already has a tab MUST focus that tab instead of opening another. Links elsewhere in the UI (a worker report, an approval, a frame, a diff comment) MUST open or focus the matching tab, not replace the current one.
- **FR-036**: A "+" button MUST open a new-tab page with a search field ("Search agents, tasks or files") and an "Open" grid of tiles for the five view kinds. Search MUST match agents (role, id, goal summary), tasks and changed files already loaded for the session, and choosing a result MUST open its scoped tab. Closing the last tab MUST show the new-tab page.
- **FR-037**: The panel header MUST offer an expand control that lets the panel fill the space beside the session rail (hiding the conversation, keeping the call strip) and restores it, and a toggle that hides or shows the panel. The call strip MUST also carry the toggle. Open tabs, the selected tab, visibility and expansion MUST persist per session in the browser.

Projects and session menu (user request 2026-12-11)

- **FR-038**: The rail MUST group sessions under projects. A project is an environment: a name, a workdir, a default model profile and a default approval mode. The rail header MUST offer "New project"; each project row MUST be collapsible, show a live or needs-you mark, and offer "New session" and a project menu (Edit, Delete). *Backend*: BE-FR-019 to BE-FR-023.
- **FR-039**: "New session" in a project MUST create the session in the project's workdir with the project's defaults, which the user MAY override for that session before creating it. Sessions created before projects existed MUST appear under projects without user action.
- **FR-040**: Each session row MUST open a session menu from a "⋯" button (on hover and focus), a right-click, or the keyboard context-menu key, with: Open in new browser tab, Pin/Unpin (P), Mark as unread/read (U), Rename (R, inline), Fork (F), Move to project ›, Export ›, Archive/Unarchive (A), and Delete (⌫, shown in `danger`). Letter shortcuts MUST work only while the menu is open. *Backend*: BE-FR-024 to BE-FR-028.
- **FR-041**: Pinned sessions MUST sort first within their project. Unread sessions MUST show an unread mark until opened. Archived sessions MUST leave the default list and appear under the Archived filter. Archive MUST be unavailable, with the reason, while the session has live agents. Delete MUST ask for confirmation that names the session and says it stops its agents and cannot be undone, and that the workdir and its files are kept.
- **FR-042**: Fork MUST create a new session in the same project with the same settings, titled "<title> (fork)", and attach the original main-agent conversation as context to the new session's first message, shown as a removable "Forked from <title>" chip on the composer. Workers and agent state MUST NOT be copied, and the UI MUST say so in the menu item's description. Move to project MUST offer only projects with the same workdir.

Runtime behaviour made visible (gap review 2026-12-11)

- **FR-043**: While at least one worker is running, the composer MUST state that sending pauses running workers until the main agent's reply ends, and that held workers stay held. During that turn, a worker paused by it (status `paused` with `hold` false) MUST show "Paused for your message", distinct from a user hold, in every agent list and the worker row.
- **FR-044**: A message sent while a main turn is running MUST be queued in the browser and shown below the conversation as queued, in order. Until it is sent it MUST be editable and removable. The UI MUST send each queued message only after the previous turn's request has ended, one at a time. While the queue is not empty, leaving the page MUST trigger the browser's leave-page warning.
- **FR-045**: A main turn that starts after a `worker.finished` event while no user message is in flight MUST be labelled as a report on that worker (title, outcome), not shown as a reply to the user. Stop and Esc MUST interrupt it like any other turn.
- **FR-046**: For a subagent that is `interrupted` and not a worker, the row and trace-header actions MUST offer "Resume worker <id>" acting on its worker instead of resume on the subagent. A `409` from any resume MUST show the server's reason inline with the matching worker action when one applies.
- **FR-047**: When the session has workers in `interrupted` status, the call strip MUST show "N workers interrupted" with Resume all and a link to each. Nothing MUST resume without the user's action.
- **FR-048**: A decided approval MUST show its outcome as text. It MUST say "Denied by you" or "Approved by you" only when this browser made the decision; otherwise it shows "Approved" or "Denied", because the runtime also denies on cancellation and restart.
- **FR-049**: Deny MUST offer an optional reason. When given, after the denial succeeds the UI MUST call `resume` with a message quoting the tool and the reason on the requesting agent. When that agent is held, the field MUST say that sending also releases the hold. When the agent has ended or the call returns `409`, the denial stands and the reason MUST be offered as a composer prefill for the main agent, sending nothing on its own.
- **FR-050**: With two or more pending approvals, the approvals list reached from the call strip (FR-006) MUST show them oldest first with requesting agent, its task, tool and full arguments, and MUST state that the call runs outside the sandbox in the session workdir. "Approve all from this agent" MUST require a confirmation listing the count and tools.
- **FR-051**: A steering message the user sends (resume with message, diff comment, deny reason) MUST show as "Sent to <agent>" and change to "Delivered" when the matching `run.steered` event arrives. `run.steered` events MUST also appear as steps in the agent's trace.
- **FR-052**: Switching the session to YOLO (FR-020) MUST state in the confirmation how many approvals are pending, that they stay pending and still need a decision, and that new gated calls from all agents, including running ones, will run without asking. Switching to Ask MUST say it applies from the next gated call.

Reliability

- **FR-053**: The composer MUST keep the draft and attachments until the server accepts the message. A failed send MUST show the error inline with Retry; `no_model_profile` MUST show the fix action (as in the profile-deleted edge case).
- **FR-054**: After an SSE reconnect during a streamed turn, the turn MUST show "Reconnected; some live output may be missing" until the agent's stored message replaces the streamed text.
- **FR-055**: A tool result in the live view whose length reaches the event payload's 4,000-character cut MUST be marked as cut, and expanding it MUST load the full result from the agent's messages.
- **FR-056**: Live updates MUST NOT move keyboard focus or the scroll position of a focused row; a virtualised list MUST keep the focused row mounted.

Settings and profiles

- **FR-057**: Each limit setting MUST state when it applies: `max_parallel_llm` and `max_fix_rounds` immediately; `max_iterations` to agent runs started afterwards; the others when an agent is built or the retention sweep runs. Saving MUST confirm with the same wording.
- **FR-058**: Deleting a model profile MUST ask for confirmation that names the sessions using it and says they will have no model until one is chosen.
- **FR-059**: The profile form MUST show when an API key is stored and state that leaving the field blank keeps it.
- **FR-060**: Each saved model profile MUST offer a Test action, in Settings and in the first-run flow after the profile is saved, that reports two results as text: whether the model answers, and whether it returns tool calls. Each result shows pass, fail with the backend's error message, or "not run", plus its latency. While a test runs, the action shows progress and can't be started again for that profile; the result stays until the profile is edited or tested again. *Backend*: BE-FR-030 to BE-FR-033. When the server lacks the endpoint, Test is hidden and "Fetch models" remains the only check.

Returning and reviewing

- **FR-061**: On opening a session, or on the tab becoming visible, when persisted events arrived since this browser last saw the session, the conversation MUST show a dismissible "Since you were away" summary: workers finished and failed, approvals waiting, and new file changes, each linked. The last-seen point MUST be kept per session in the browser.
- **FR-062**: Every session MUST show its totals (duration, total tokens, workers by outcome, approvals) from the session menu and the Trace header.
- **FR-063**: Each fact MUST link to the trace of the agent that recorded it, and each task MUST link to the agents that worked on it when known.
- **FR-064**: Messages, tool-call arguments, tool results and approval arguments MUST each offer a copy action.

Generation speed

- **FR-065**: The UI MUST show an estimated generation speed in tokens per second (t/s), worked out entirely in the browser, for each LLM call it watched stream live:
  - **Live**: the streaming main turn and each running agent's row show the current call's output speed, updated at most once per second.
  - **Per call**: each assistant step in the trace shows its output t/s.
  - **Per agent**: the Agents table shows the agent's latest output t/s, with its average over the agent's calls on hover and focus.
  - **Per session**: the session totals (FR-062) show the average output t/s over the calls watched since the page opened, labelled "since this page opened".
  Output t/s is `output_tokens` of the call's `llm.usage` event divided by the time between that call's first streamed delta (`llm.delta` or `llm.tool_delta`) and its `llm.usage` event, using the events' `created_at`. It needs no backend, runtime or SDK change. Every readout is an estimate: it shows "≈" and says "estimated" in its accessible name and tooltip. Streamed deltas are not stored, so calls that finished before the page opened or before a reload show "—", as does a call with no usage, no output tokens, or under 250 ms of streaming. Prompt (prefill) t/s and time to first token are not shown.
- **FR-066**: Settings → Display MUST offer "Show generation speed (tokens/s)", on by default. Turning it off MUST hide every t/s readout from FR-065 at once, in every view, without a reload, and MUST NOT hide token counts or context bars. The choice MUST be kept in the browser and apply to all sessions.

### Key Entities

- **Session**: one production "day": title, workdir, model profile, approval mode; owns all agents.
- **Agent**: main agent, worker (Information Digester), or role subagent (Fact Finder, Task Analyzer, Task Assessor, Task Executor, Result Reviewer); has status, hold, parent, task id, sandbox dir.
- **Worker goal**: versioned text plus summary; each version maps to a revision colour.
- **Task**: node in a worker's task tree with status and result.
- **Fact**: statement with source and recording agent.
- **Approval**: pending/decided tool call needing the user in Ask mode.
- **File change**: diff with revert state, linked to its agent.
- **Frame**: one capture of an agent's virtual display, linked to its agent and step.
- **Diff comment**: a user note on one line of a file change, delivered as a steering message to the change's agent or drafted for the main agent.
- **Notification preference**: per-browser opt-in for background notifications, with the browser's permission state.
- **Project**: an environment grouping sessions: name, workdir (or a scratch area that gives each session a fresh folder), default model profile and default approval mode.
- **Session flags**: per-session pinned, archived and unread state and project membership, stored by the backend, not the agent runtime.
- **Queued message**: a message the user sent during a running main turn, held in the browser until that turn ends; editable and removable until sent.
- **Steering message**: a user message delivered to one agent through `resume` (resume with message, diff comment or deny reason), with sent and delivered states.
- **Last-seen point**: per-browser, per-session marker of the newest event the user has seen, used for the away summary.
- **Attachment**: a file the user added to a message, uploaded through the backend and referenced in the message only by the path the backend returned.

### Backend Dependencies

The backend contract (routes, fields, limits, storage, error codes) is defined only in `src/tinycua-backend/specs/ui-redesign-api/spec.md`. This spec cites its requirements as BE-FR-nnn.

| UI requirement | Backend requirement | UI without it |
|---|---|---|
| FR-005 context bar | BE-FR-009 to BE-FR-011 (context size and window per agent) | Latest `llm.usage` from the event stream against the session profile; "unknown" without usage |
| FR-008 goal revisions | BE-FR-001 to BE-FR-003 (goal history) | Page-lifetime cache; earlier revisions without line markers |
| FR-011, FR-015 frame timeline | BE-FR-004 to BE-FR-008 (frame list) | `screen.frame` events; capture time instead of a step link |
| FR-038 to FR-042 projects and session menu | BE-FR-019 to BE-FR-028 (projects, session flags, fork) | Rail falls back to today's flat day-grouped list; menu offers only Rename, Export and Delete |
| FR-060 connection test | BE-FR-030 to BE-FR-033 (profile test) | Test hidden; "Fetch models" only |
| FR-033 attachments | BE-FR-014 to BE-FR-018 (attachment upload), BE-FR-029 (attachment delete) | Upload missing: attach button hidden with the reason. Delete missing: removing a chip only drops it from the message, with the note that the file stays in the session folder |

## Success Criteria

- [ ] From a cold open of a running session, a user can name every agent that needs them in under 5 seconds (moderated test, 5 users).
- [ ] Approving a pending approval takes at most 2 actions from any view.
- [ ] Status is identifiable with colour disabled (greyscale screenshot review of every status mark).
- [ ] WCAG 2.2 AA contrast for text and status marks in both themes.
- [ ] Trace filter/search responds in under 200 ms on a 10k-message session.
- [ ] Agent list stays at 60 fps scrolling with 100 agents.
- [ ] Every feature listed in the current README "UI overview" still works (regression checklist).
- [ ] A new user reaches a first sent message without reading the README.
- [ ] With notifications on and the tab hidden, a pending approval is noticed without returning to the tab (moderated test, 5 users).
- [ ] Feedback on a changed line reaches the agent in at most 3 actions (comment, type, send).
- [ ] No sent text is lost: a failed send, a queued message and a page leave with queued messages are each recoverable or warned about (manual pass).
- [ ] Every `409` from control, resume or approval routes shows a reason and a next action, never a bare error.
- [ ] Users can say, before sending, that their message pauses running workers (moderated test, 5 users).

## Testing Plan

### Unit Tests

- Status → mark/label mapping covers all eight `AgentStatus` values.
- Revision colour mapping for goal versions 0–9 and wrap-around beyond.
- Goal line diff marks only changed lines.
- Context bar thresholds (0%, 79%, 80%, 100%, over 100%).
- Context source: AgentSummary fields used when present; otherwise the latest `llm.usage.input_tokens` (not the cumulative sum) and the session profile's window; "unknown" without usage.
- Backend detection: the backend spec's additions are used when present and the fallbacks otherwise, with identical rendering for the same data.
- Trace filter/search reducer over synthetic message sets.
- Call strip counts from a reduced session state.
- Notification decision: fires only when enabled, permitted and hidden; groups a burst into one per session; ignores other event types.
- Worker row selection: running, paused and held workers shown; ended and non-worker agents excluded; hidden when empty.
- Diff comment routing: live agent → `resume` body with path, line and comment; ended agent or no agent → composer prefill, no request.
- Conversation detail mapping for Normal, Reasoning and Verbose, including the persisted default.
- Session rail filter over sessions with mixed live, pending and ended states.
- Shortcut handler: Esc interrupts only without an open overlay; `?` and digits ignored inside text fields.
- Session rail: grouping by project, pinned first, unread mark cleared on open, Archived filter, menu letter keys only while open, Archive disabled with live agents, Move lists same-workdir projects only.
- Fork chip: context prepended once on first send, removable, trimmed note.
- Side panel tabs: open focuses an existing tab with the same kind and scope; close selects the neighbour, and the last close shows the new-tab page; new-tab search matches agents, tasks and files and opens scoped tabs; state restores per session.
- Attachment state: uploading, ready and failed transitions; Send disabled until all are ready; remove on hover, focus, context menu and Delete key, with focus moving to the next chip; removing an uploading chip cancels it; no remove on sent chips; "Attached:" list built from ready paths in order; non-vision warning only for images.
- Model picker: lists profiles, sends `model_profile_id`, reverts on `422`.
- Approval mode: YOLO requires confirmation; Ask applies immediately; the composer renders no mode control.
- Interrupt-pause label: `paused` with `hold` false during a main turn maps to "Paused for your message"; `hold` true maps to the user hold; the composer note shows only with a running worker.
- Message queue: enqueue while busy, edit, remove, send in order one at a time after each turn ends, keep order across an interrupt, leave-page warning only while non-empty.
- Report-turn labelling: a main turn after `worker.finished` with no user send in flight is labelled with that worker; a turn started by a user send is not.
- Resume routing: interrupted non-worker subagent offers "Resume worker"; a worker offers resume on itself; `409` shows the reason inline.
- Approval outcome text: "by you" only for decisions made in this browser.
- Deny reason routing: live agent → `resume` with quoted tool and reason after a successful deny; held agent shows the release note; ended agent or `409` → composer prefill, no request.
- Steer delivery: sent state until the matching `run.steered` event, then delivered.
- Send failure keeps draft and attachments; Retry resends the same text.
- Cut-result detection at the 4,000-character payload limit.
- Away summary: built from events after the last-seen point; empty summary not shown; dismiss advances the point.
- Settings apply-time copy per limit key.
- Generation speed: output tokens ÷ (usage time − first delta time), always marked estimated; "—" for calls not watched live, no usage, zero output tokens or under 250 ms; per-agent latest and average; session average over watched calls only.
- Speed setting: default on; off hides every t/s readout and leaves token counts and context bars; persisted value read on load; unknown value falls back to on.
- Connection test display: pass, fail with message and "not run" for each check; Test disabled while running; result cleared on profile edit; Test hidden when the route returns `404` for the path or `405`.

### Integration Tests

- Session state fed with a recorded SSE event log renders the agent table, counts, and approvals correctly.
- Approve from the call strip shortcut decides the right approval and handles `409`.
- Pause → resume with message → cancel from an agent row calls `/api/agents/{id}/control` with the right body.
- First-run flow with an empty profile list ends in a created profile and session.
- Screen timeline built from frame events selects frames in order.
- Recorded event log with the tab marked hidden produces the expected notifications through a mocked `Notification`.
- Sending a diff comment calls `/api/agents/{id}/control` with `resume` and the quoted message, and a `409` keeps the draft and offers the main-agent prefill.
- Esc during a live main turn calls `POST /api/sessions/{id}/interrupt`.
- Attaching a file calls the backend upload, and sending posts text ending with the "Attached:" list; a server without the upload hides the button; an upload rejected as too large marks the chip failed; removing a ready chip calls the backend attachment delete with its path, and a failed delete still removes the chip and shows the note.
- Settings overlay switches approval mode through `PATCH /api/sessions/{id}` after the YOLO confirm.
- Two messages sent during a running turn produce two `POST /api/sessions/{id}/messages` calls, each only after the previous one returns.
- Deny with a reason calls `POST /api/approvals/{id}/decide` with `approve: false`, then `POST /api/agents/{id}/control` with `resume` and the quoted message.
- "Resume worker" on an interrupted subagent calls control on the worker's id, not the subagent's.
- A recorded event log with a dropped stream mid-turn shows the reconnect notice and replaces it with the stored message.
- A failed `POST /api/sessions/{id}/messages` (network error, `500`, `409 no_model_profile`) keeps the draft.
- Test on a saved profile calls `POST /api/model-profiles/{id}/test` and renders both checks.
- A recorded event log renders live, per-step, per-agent and session t/s; turning the Display setting off removes every readout without a reload.

### Manual Tests

- Keyboard-only pass of every view and dialog.
- Greyscale and reduced-motion pass.
- Live run against a local small model with 2+ workers, including an interrupted-then-resumed server restart.
- Mobile width (390 px) read-approve-pause pass.
- Notification pass in Chrome, Firefox and Safari: grant, deny, and focus-on-click.
- Live run: attach a screenshot and a text file, send, and confirm the main agent opens both with `read` (image viewed only on a vision profile).
- Live run with 2 workers: send a message, confirm the "Paused for your message" state and that both workers resume after the reply; queue two messages and remove one before it is sent.
- Server restart mid-run: interrupted-workers banner, Resume all, and the decided card of an approval that was pending during the restart.
- Leave the tab for 10 minutes during a run, return, and check the away summary against the trace.
