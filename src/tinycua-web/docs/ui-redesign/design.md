# Design Document: TinyCUA Web UI Redesign

**Spec**: `./spec.md`
**Status**: Draft
**Last Updated**: 2026-12-11

## Overview

The redesign keeps every feature and the API but gives TinyCUA a visual world taken from film production paperwork: the **call sheet** (who is on set, in which department, doing which scene, right now) and **colour-coded script revisions** (each rewrite printed on the next colour of paper, with an asterisk in the margin beside every changed line). A run maps cleanly onto a production day: the main agent directs, workers are departments, subagents are crew, tasks are scenes, and each Information Digester goal rewrite is a new revision. The world contributes only type, palette, density and one signature move. Layout, navigation and controls stay standard web components, and product terms (agent, worker, task, goal) stay in every label. The metaphor shapes the visuals and never appears as copy.

The direction was chosen through Impeccable's direction roll (seed reference `seed:6bf98f29c3abd7c8`, assigned direction, chosen by the user over "The Conductor's Score" and the category standard). Sketch: `.impeccable/mocks/decision/assigned.html`.

Interaction patterns for attention and steering (FR-027 to FR-032) come from a study of the Codex app and Claude Code desktop (`references.md`). Only their behaviour is adopted.

**Revision 2026-12-11: hybrid with LanguageGUI.** At the user's request the visual base now follows the LanguageGUI chat UI kit for the chat surfaces:

- the Inter type scale;
- a light grey ground with white rounded cards and soft shadows;
- message cards with an avatar header and an action row;
- the composer card with a tool row (attach, model picker, send);
- the sidebar structure and a navy dark mode.

The Call Sheet & Revisions world keeps what carries runtime data: status marks, goal revision colours with Courier Prime goal text, the context bar, the dense work panel, and "the one saturated colour is pressable". The direction contract below still applies to those pieces. Where it describes the ink rail, Atkinson type or flat surfaces, the hybrid in `style.md` replaces it.

## Direction contract

- **THESIS**: TinyCUA is a production day you supervise. The call sheet shows the whole cast at once, and goal rewrites show up as script revisions. It refuses the category default: a grey three-pane chat clone with coloured status dots.
- **OWN-WORLD**: Production-ink blue shell rail; cool stock-white work surfaces; the script-revision colour sequence (white, blue, pink, yellow, green, goldenrod…) reserved for goal versions; cobalt only on things you can press; status drawn as printed marks; goals and briefs set in screenplay Courier; everything else in a hyperlegible workhorse sans; one-pixel rules, small radii, dense tables.
- **STORY**: The user sees who is working, who needs them and who is stuck. They act in one step (approve, pause, steer) and can trace any result back to its goal revision, task, step and frame.
- **FIRST VIEWPORT**: Left: an ink rail of sessions grouped by day. Top: the call strip with session title, model, Ask/YOLO and live status counts (the "needs you" count in cobalt). Centre: the main-agent conversation with inline approval cards and the composer. Right: the Agents call-sheet table (agent, status mark, context bar, current task) above the selected worker's goal, banded in its revision colour with margin asterisks.
- **FORM**: Call Sheet & Revisions; grounded candidate 3 of 7; `seed:6bf98f29c3abd7c8`.
- **SIGNATURE MOVE**: Goal revisions. Each `goal_version` gets the next revision colour as a band. Lines changed from the previous version carry a margin asterisk, and the version chips form a coloured history you can step through.
- **RAISES** (borrowed from challengers the roll declined):
  - from *Centre-Rail Reference Setting*: status is shown as printed marks, never colour alone.
  - from *Cassette J-Card*: context is shown as tape length, a fixed-length bar that visibly cannot overflow.
  - from *Warm Consumer App*: the one saturated colour is always something you can press.
- **FINISH**: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance.

## Architecture

### Components and Interactions

```text
┌──────────┬────────────────────────────────────────────────────────────────────┐
│ Session  │ Call strip: title · profile · Ask|YOLO · ●needs you ◐running · live [▯]│
│ sidebar  ├───────────────────────────────┬────────────────────────────────────┤
│          │ Conversation (main agent)     │ [Agents ×][Trace·W3fa1 ×][+]  ⤢  ▯ │
│ PROJECTS │  messages · reasoning ·       │ ────────────────────────────────── │
│ ▾ tinycua│  tool cards · worker reports ·│  one focused view:                 │
│   📌run A│  approval cards               │  Agents call-sheet table           │
│ ▸ scratch│                               │  or Trace / Tasks / Changes /      │
│          │ ◐ W·3fa1 goal…⏸  ◐ W·9c41 …⏸ │  Screen, optionally scoped to one  │
│          │ ┌ Composer ────────────────┐  │  agent or file                     │
│ Settings │ │ 📎 model ▾        Send ➤ │  │                       ↔ resizable  │
└──────────┴─┴──────────────────────────┴──┴────────────────────────────────────┘

New-tab page (after "+" or closing the last tab):
┌────────────────────────────────────┐
│ [+ New tab ×]                 ⤢  ▯ │
│                                    │
│  ( 🔍 Search agents, tasks or files ) │
│                                    │
│  Open                          ⋯  │
│  [Agents] [Tasks] [Trace]          │
│  [Changes] [Screen]                │
└────────────────────────────────────┘
```

- **Session rail**: sessions grouped under collapsible projects (FR-038), pinned first and then by most recent activity, each with a live-agent count or final status and an unread mark. The header holds the filter (All, Needs you, Live, Ended, Archived) and "New project". A project row shows its name, a live or needs-you mark, and on hover or focus "+" (New session) and "⋯" (Edit project, Delete project). Each session row opens the session menu (FR-040) from "⋯", right-click or the context-menu key; Rename edits the title in place, Fork and Move use submenus or a short dialog, and Delete uses a danger confirm. Sessions with pending approvals carry a cobalt count (FR-031). It collapses to icons. Settings sits at its foot.
- **Call strip**: the session header and live summary. Status counts are buttons that filter the Agents table or jump to the next pending approval (FR-001, FR-002, FR-006). The connection state sits at the far right (FR-026). The model and Ask/YOLO show as read-only labels. The mode label opens the settings overlay, and YOLO is shown in `warn` with "tools run without asking".
- **Composer card**: the LanguageGUI prompt box. Attachment chips sit above the textarea, and a tool row below holds the attach button, the model picker, and Stop/Send on the right. Files are attached by picker, drag and drop, or paste, and each is uploaded through the backend's attachment upload. The returned paths are appended to the message text as an "Attached:" list (FR-033). The model picker sets the session's model profile and notes that it applies from the next turn (FR-034).
- **Conversation**: the current ChatView, restyled. Approval cards use the cobalt action border. Tool and worker cards use status marks. A detail control in the conversation header switches Normal (reasoning collapsed, one line per tool call), Reasoning (reasoning open, tools one line) and Verbose (everything open) (FR-030).
- **Worker row**: a single-line strip directly above the composer, one chip per running, paused or held worker: status mark, short id, goal summary in Courier (truncated, full on focus), and pause or resume. It scrolls horizontally past four workers and is absent when there are none (FR-028).
- **Side panel** (Codex-style, FR-035 to FR-037): a tab strip of closable tabs, each showing one focused view. Kinds are Agents, Tasks, Trace, Changes and Screen; Trace and Screen tabs may be scoped to one agent and Changes to one file, with the scope in the tab label ("Trace · W·3fa1"). Opening a link anywhere (worker report, approval, frame, diff comment, a status count) opens or focuses the matching tab instead of switching the whole panel.
  - "+" opens the new-tab page: a pill search field and an "Open" grid of five tiles. The search covers agents, tasks and changed files already in client state, and a result opens a scoped tab. The "⋯" menu holds "Close all tabs" and "Reset panel".
  - The header's right side holds expand (⤢: the panel takes the conversation's space, keeping the sidebar and call strip; Esc or ⤢ again restores) and the panel toggle (▯), which the call strip repeats.
  - It is resizable and its width persists (FR-022). Tabs, the selected tab, visibility and expansion persist per session. Below 900 px it becomes a full-screen sheet with the same tab strip (FR-025).
  - **Agents**: table with indentation by depth, status mark and label, context bar, latest output t/s, current task, and row actions on hover or focus (FR-003, FR-004, FR-005, FR-007, FR-009, FR-065).
  - **Tasks**: per-worker goal block with revisions (signature move, FR-008), task tree with status marks, and facts.
  - **Trace**: filter bar (agent, role, kind, tool) and search, a virtualised step list with per-step tokens and a context curve, and links to changes and frames (FR-013 to FR-015).
  - **Changes**: diff list with revert, each change linked to its agent and step. Hovering or focusing a diff line shows a "+" that opens an inline comment box; Send routes the comment as FR-029 describes, and sent comments stay pinned to their line for the page's lifetime.
  - **Screen**: large frame, agent picker, filmstrip timeline, expand mode (FR-010 to FR-012).
- **Settings page**: a route (`#/settings/<section>`) replaces the modal (FR-020). Its sections are Session (the open session's approval mode, title, read-only workdir, and new-session defaults), Model profiles, Limits, Web access, Storage, Notifications and Display (generation speed on or off, FR-066).
- **Settings overlay**: the Session section in a 480 px side sheet, opened from the call strip's mode label without leaving the conversation. Switching to YOLO asks for confirmation (FR-020).
- **Command palette**: global Cmd/Ctrl+K (FR-023).
- **Shortcuts**: one keydown handler on the document. `?` opens the shortcut sheet, Esc interrupts a running main turn when no overlay is open, and 1–5 select Agents, Tasks, Trace, Changes and Screen. Keys typed into text fields are left alone, except Esc in the composer. The existing approve-next shortcut (FR-006) is listed on the same sheet (FR-032).
- **Notifications**: a hook on the session's event stream that, when enabled in Settings and `document.hidden` is true, raises a browser `Notification` for `approval.requested`, `worker.finished` and `agent.status` → `failed`, at most one per session per 10 s, using the notification `tag` to replace rather than stack. Clicking focuses the window and navigates to the item (FR-027).
- **First-run view**: shown when the profile list is empty (FR-018).

### Visual System

This section records the decisions. `style.md` expands them into component-level rules, measured contrast for every token and revision tint, the LanguageGUI basis and licence notes, copy rules and an accessibility checklist.

Colour (hybrid; light theme, with the dark theme in navy):

| Token | Light | Dark | Job |
|---|---|---|---|
| `ink` | `#1E2A4A` | `#E6EAF2` | Primary text |
| `sidebar` | `#FFFFFF` | `#151C30` | Session sidebar (LanguageGUI style; replaces the ink rail) |
| `ground` | `#F5F7FA` | `#18223B` | App ground |
| `sheet` | `#FFFFFF` | `#1F2A47` | Panels, tables, cards, composer |
| `rule` | `#E3E7EE` | `#33416A` | One-pixel separators |
| `muted` | `#5C6A88` | `#9AA6C2` | Secondary text, ended agents |
| `action` | `#1A6FD6` | `#5AA2FF` | Buttons, approvals, focus ring, "needs you"; nothing decorative. LanguageGUI's blue, darkened from about `#2388FF`, which is only 3.5:1 under white text |
| `on-action` | `#FFFFFF` | `#0F1629` | Text on `action` fills |
| `danger` | `#B3261E` | `#FF8A80` | Failed, deny, destructive confirms |
| `warn` | `#8A5A00` | `#F2C14E` | Context near-full, reconnecting |
| `edge` | `#7D89A3` | `#6B7BA3` | Control boundaries (inputs, secondary buttons, context bar track); meets 3:1 where `rule` (1.4:1) does not |
| `add` | `#1A6E33` | `#6FD08C` | Diff additions (sign and 12% tint) only |

Revision colours, in industry order and used only for goal versions (v0 = white): white `#FFFFFF`, blue `#BFD7F2`, pink `#F6C6D0`, yellow `#F7E58A`, green `#C8E6B5`, goldenrod `#E9B949`, buff `#EAD9B5`, salmon `#F4B6A0`, cherry `#E58C9A`. Past v8 the sequence wraps with a "double" marker (for example "Double Blue"). In dark mode each revision colour is used for the band edge, with an 18% tint behind the text. Text on a revision tint must meet 4.5:1 contrast, so only `ink` text is used on tints (`muted` fails on every tint except white; measured values in `style.md`).

Typography:

- UI: **Inter**, weights 400, 600 and 800 (LanguageGUI), self-hosted (no runtime Google fetch, since the product is local-only).
- Goals, briefs and task descriptions (the "script" an agent follows): **Courier Prime**. This is the one place the world's typeface carries meaning.
- First-run heading only: **DM Serif Display** (LanguageGUI's display face).
- Code, diffs and tool arguments: the system monospace stack (`ui-monospace, SFMono-Regular, Menlo, monospace`).
- LanguageGUI's steps: 12 (meta), 14 (work panel), 16 (chat and composer), 18 (goal body), with headings at 14, 16, 18 and 20 in 600 weight. Product UI does not use fluid type.

Status marks (SVG, 10 px, `currentColor`, always paired with a text label in tables):

| Status | Mark |
|---|---|
| pending | hairline ring |
| running | half-filled ring (rotates slowly; static under reduced motion) |
| awaiting_approval | filled disc in `action` |
| paused / hold | ring with a vertical bar |
| done | filled disc in `ink` |
| failed | ring with a cross, `danger` |
| cancelled | ring struck through horizontally, `muted` |
| interrupted | broken ring, `warn` |

Shape and density: 8 px radius on controls, 12 px on cards and 16 px on the composer and dialogs (LanguageGUI). Soft shadows go only on message cards, the composer and floating layers; tables and the work panel stay flat. Approval cards are the only element with a 2 px border. Table rows are 32 px tall (28 px in compact density). Spacing follows a 4 px scale. Motion runs at 150–200 ms and only signals state changes: an approval arriving, a row status changing, the panel sliding. Nothing animates on page load.

### Affected Components

| Component | Change Type | Notes |
|---|---|---|
| `src/index.css` | Modified | Replace neutral Tailwind tokens with the token set above via `@theme`; restyle `.btn`, `.input`, `.card`, `.markdown` |
| `src/theme.ts` | Modified | Keep logic; apply tokens through the `dark` class |
| `src/App.tsx` | Modified | Hash routes for session and settings; first-run gate; resizable panel |
| `components/Sidebar.tsx` | Deleted | Replaced by `components/rail/SessionRail.tsx`: project groups, pinned and unread, Archived filter, live counts, collapse (FR-038, FR-041) |
| `components/rail/SessionMenu.tsx` | New | Session menu with letter keys, inline rename, Fork, Move, Export, Archive, Delete confirm (FR-040 to FR-042) |
| `components/rail/ProjectDialog.tsx` | New | Create and edit project: name, workdir, default profile, default approval mode (FR-038) |
| `components/chat/ForkContextChip.tsx` | New | "Forked from …" chip; prepends the fork context on the first send (FR-042) |
| `components/TopBar.tsx` | Modified | Becomes `CallStrip`: status counts, connection state, next-approval jump |
| `components/StatusBadge.tsx` | Modified | Becomes `StatusMark` + label using the SVG marks |
| `components/panel/SidePanel.tsx` | New | Tab strip, expand and toggle controls, focused view host; replaces the fixed five-tab switcher (FR-035, FR-037) |
| `components/panel/PanelLauncher.tsx` | New | New-tab page: search over agents, tasks and changed files; "Open" tiles; "⋯" menu (FR-036) |
| `state/panelTabs.ts` | New | Reducer for open, focus, close, reset; tab identity is `{kind, scope}`; persistence per session |
| `components/panels/AgentsPanel.tsx` | Modified | Call-sheet table, context bar, row actions, virtualisation |
| `components/panels/TasksPanel.tsx` | Modified | `GoalRevisions` block (signature move) |
| `components/panels/TracePanel.tsx` | Modified | Filters, search, token curve, step links |
| `components/panels/ScreenPanel.tsx` | Modified | Filmstrip timeline, expand mode |
| `components/panels/ChangesPanel.tsx` | Modified | Link to agent and step |
| `components/dialogs/SettingsDialog.tsx` | Deleted | Replaced by `pages/SettingsPage.tsx` (`ProfileForm` reused) |
| `components/ContextBar.tsx` | New | Fixed-length context budget bar |
| `components/GoalRevisions.tsx` | New | Revision band, version chips, line markers |
| `components/CommandPalette.tsx` | New | Cmd/Ctrl+K |
| `pages/FirstRun.tsx` | New | No-profile onboarding |
| `state/session.ts` | Modified | Derive status counts, per-agent context use, frame lists from events |
| `components/chat/WorkerRow.tsx` | New | Worker chips above the composer with pause/resume (FR-028) |
| `components/chat/ChatView.tsx`, `Messages.tsx`, `AgentConversation.tsx` | Modified | Detail control; reasoning and tool expansion follow the setting (FR-030) |
| `components/chat/Composer.tsx` | Modified | LanguageGUI composer card with tool row; accepts a prefill (quoted diff comment) without sending (FR-029); attachments and model picker (FR-033, FR-034) |
| `components/chat/AttachmentChips.tsx` | New | Chips with upload progress, failure and retry, the non-vision warning, and remove on hover, focus, context menu or Delete key (FR-033) |
| `components/chat/ModelPicker.tsx` | New | Profile dropdown in the composer; `PATCH /api/sessions/{id}` with `model_profile_id` (FR-034) |
| `components/SettingsOverlay.tsx` | New | Side sheet with the Session section, approval mode and YOLO confirm (FR-020) |
| `components/DiffView.tsx` | Modified | Line-level "+" and inline comment box (FR-029) |
| `components/ShortcutSheet.tsx` | New | `?` sheet listing every shortcut (FR-032) |
| `hooks/useShortcuts.ts` | New | Document keydown handler with text-field and overlay guards (FR-032) |
| `hooks/useNotifications.ts` | New | Background notifications from the event stream (FR-027) |
| `components/settings/ProfileTest.tsx` | New | Test action and the two check results per saved profile (FR-060) |
| `pages/SettingsPage.tsx` | New | Sectioned settings page replacing the modal (FR-020): Session (approval mode, title, new-session defaults), Model profiles, Limits, Web access, Storage, Notifications, Display |
| `state/messageQueue.ts` | New | Queued messages while a main turn runs: enqueue, edit, remove, drain one at a time after each turn's request ends; draft kept on send failure (FR-044, FR-053) |
| `components/chat/QueuedMessages.tsx` | New | Queued list below the conversation with edit and remove (FR-044) |
| `components/chat/ApprovalCard.tsx` | Modified | Optional deny reason, outcome text with "by you" only for local decisions, outside-sandbox note, copy (FR-048 to FR-050) |
| `components/ApprovalsList.tsx` | New | Pending approvals oldest first with agent, task and full arguments; "Approve all from this agent" with confirm (FR-050) |
| `components/chat/ReportTurnLabel.tsx` | New | Label for main turns started by `worker.finished` (FR-045) |
| `components/InterruptedBanner.tsx` | New | "N workers interrupted" with Resume all (FR-047) |
| `components/chat/AwaySummary.tsx` | New | "Since you were away" digest from events after the last-seen point (FR-061) |
| `components/SessionTotals.tsx` | New | Duration, tokens, workers by outcome, approvals, average output t/s; used by the session menu and Trace header (FR-062, FR-065) |
| `components/SpeedReadout.tsx` | New | One t/s readout (live, per step, per agent); renders nothing when the Display setting is off (FR-065, FR-066) |
| `state/speed.ts` | New | Pure per-call speed estimate from live event times; browser only, no backend change (FR-065) |
| `state/steers.ts` | New | Steering messages with sent and delivered state, matched to `run.steered` (FR-051) |
| `src/tinycua-backend` | Separate spec | Not changed by this design. Its additions are specified only in `src/tinycua-backend/specs/ui-redesign-api/`; see Backend Dependencies |
| `src/tinycua`, `src/tinycua-sdk` (agent runtime and SDK) | Unchanged | Neither this redesign nor the backend spec touches agents, roles, tools, prompts, compaction or events |
| `api/types.ts`, `api/client.ts` | Modified | Optional types and calls for the backend additions, shaped exactly as the backend design's contracts; a missing route or field means "use fallback"; upload progress via `XMLHttpRequest` |
| `public/fonts/` | New | Self-hosted Inter, Courier Prime, DM Serif Display (WOFF2) |

## Data Model

| Entity or Schema | Change | Migration / Compatibility |
|---|---|---|
| Client session state (`state/session.ts`) | Add `statusCounts`, `contextUse[agentId]`, `frames[agentId][]` derived from existing events | Pure reducer additions; existing tests stay valid |
| Side panel tabs | Per session: `{tabs: [{kind: agents \| tasks \| trace \| changes \| screen \| new, scope?: agentId \| path}], selected, open: bool, expanded: bool}` in `localStorage` key `tinycua-panel-<sessionId>` | Unknown kinds dropped; a missing scope target renders a "no longer in this session" note; corrupt value resets to one Agents tab, open, not expanded |
| `localStorage` | Add `tinycua-panel-width`, `tinycua-density`, `tinycua-chat-detail` (`normal` \| `reasoning` \| `verbose`), `tinycua-notify` (`on` \| `off`), `tinycua-show-tps` (`on` \| `off`) and `tinycua-rail-filter`; keep `tinycua-theme` | Missing or unknown values fall back to defaults (`normal`, `off`, `on` for speed, `all`) |
| Projects and session flags | Read from the backend (BE-FR-019 to BE-FR-028) and kept in client state; the rail refetches after each menu action and on focus | Older server: flat list grouped by day; menu shows only Rename, Export and Delete |
| Session rail pending counts | Per-session pending-approval count from `GET /api/sessions/{id}/approvals?status=pending`, refreshed on focus and every 30 s for sessions other than the open one; the open session uses its event stream | No API change; see Risks for many sessions |
| Diff comments | Client-only list per change (`{changeId, line, text, status: draft \| sent \| redirected}`) for the page's lifetime | Nothing is stored server-side; the steering message itself is in the agent's transcript |
| Goal history | Backend goal history (BE-FR-001) when present; otherwise the client caches each `goal` text seen per `goal_version` during the page's lifetime | Revisions made before the page loaded show without line markers until the API supplies history |
| Frames | Backend frame list (BE-FR-004) when present; otherwise `frames[agentId][]` from `screen.frame` events, which the stream replays from the session start because the UI connects without `since` | Fallback has no step link and learns that an image was pruned only from its `404` |
| Context use | Backend context size and window (BE-FR-009, BE-FR-010) when present; otherwise `contextUse[agentId]` = `input_tokens` of the agent's latest `llm.usage` event (not the cumulative sum the UI keeps today) against the session profile's `max_context` | Fallback window can be wrong for a live agent after a profile switch; acceptable until the fields land |
| Composer attachments | Client list per draft: `{localId, file, status: uploading \| ready \| failed, progress, path?, error?}`; cleared after Send | Removing a ready chip calls the backend attachment delete (BE-FR-029) with its path; on an older server, or if the delete fails, the file stays in the session folder and a toast says so |
| `localStorage` (composer) | Draft text per session, `tinycua-draft-<sessionId>` | Optional convenience; missing key means an empty draft |
| Queued messages | Client-only list per session: `{localId, text, attachments}` for the page's lifetime; drained in order | Lost on page leave, so a leave-page warning shows while non-empty; nothing stored server-side |
| Steering messages | Client-only list: `{agentId, text, status: sent \| delivered}`; delivered on a `run.steered` event for that agent whose `content` contains the sent text | Unmatched entries stay "Sent"; the agent's transcript remains the source of truth |
| Local decisions | Set of approval ids decided in this browser for the page's lifetime | After a reload, decided cards show "Approved" or "Denied" without "by you" |
| `localStorage` (away summary) | `tinycua-seen-<sessionId>` = highest persisted `seq` the user has seen | Missing value: no summary on first open |
| Backend additions | None in this design | Defined in `src/tinycua-backend/specs/ui-redesign-api/design.md`; the UI detects them per response and switches from its fallbacks |

## API / Interface Contracts

| Interface | Input | Output | Failure Behavior |
|---|---|---|---|
| `CallStrip` | session, agents, approvals, connection state | Counts as buttons; next-approval jump | No session: shows only the brand and theme. No profile: "No model profile" with a fix link |
| `StatusMark` | `AgentStatus`, `hold` | SVG mark + visually hidden or visible label | Unknown status: hairline ring with the raw status text |
| `ContextBar` | Context size and window (backend, or the fallback above) | Fixed-width bar; near-full at ≥80%; value on focus | Unknown size: empty bar labelled "unknown". Over 100%: full bar with overflow marker and text |
| `GoalRevisions` | Backend goal history, or goal, version and cached prior texts | Band, chips, asterisked lines | No prior text cached: band and chips only, with the note "changes from v{n−1} unavailable" |
| `AgentsTable` | agent tree, work | Virtualised rows with actions | Control `409` (agent ended): inline "Agent already ended", row refreshes |
| `ScreenTimeline` | frames per agent (backend frame list, or `screen.frame` events) | Filmstrip, selected frame, step link when the backend gives one | No frames: placeholder explaining that no capture exists yet. Frame listed as unavailable or image `404`: "pruned" slot. No step link: capture time instead |
| `TraceFilter` | messages, filter state | Filtered list, match index | No matches: empty state with a "Clear filters" action |
| `CommandPalette` | sessions, agents, actions | Ranked results; Enter runs | Action errors surface in the global alert bar |
| `WorkerRow` | agents, work | Chips for running, paused and held workers | No such workers: renders nothing. Control `409`: chip refreshes from the agent list |
| `DiffComment` | change, line, text | `resume` with `message` = `` Comment on `<path>` line <n>: <text> `` to the change's agent | Agent ended, unknown or `null`: composer prefill for main, no request. `409`: draft kept, "Agent already ended", prefill offered |
| `ConversationDetail` | setting | Expansion state for reasoning and tool cards | Unknown stored value: `normal` |
| `SpeedReadout` | first-delta and `llm.usage` event times, output tokens, Display preference | "≈ 42 t/s" with "estimated" in its accessible name | Call not watched live, no usage, zero output tokens or under 250 ms of streaming: "—". Setting off: renders nothing |
| `useNotifications` | event stream, preference, `document.hidden` | `Notification` per grouped event | API unsupported or permission `denied`: setting disabled with the reason; never re-prompts on its own |
| `SidePanel` | panel state, session data | Focused view, tab strip | Restored scope missing: note with Close. Approval arrives while expanded: collapse expansion and scroll to the approval card |
| `PanelLauncher` | query, agents, work, changes | Ranked results by kind; tiles | No match: "No agents, tasks or files match" with the query; empty session: tiles only |
| `useShortcuts` | key events, overlay state, focus target | Interrupt, sheet, open or focus a panel tab | Focus in a text field: ignored except Esc in the composer. Overlay open: Esc closes it only. Interrupt error: global alert bar |
| `SessionRail` filter | sessions, pending counts, live state | Filtered list | Count request fails: session shown without a badge; filter treats it as unknown and keeps it under All only |
| `/api/agents/{id}/control` | existing | existing | `409` handled as above |
| `/api/sessions/{id}/interrupt` | existing | `{"stopped": bool}` | `stopped: false`: no-op, no error shown |
| `ModelPicker` → `PATCH /api/sessions/{id}` | `{"model_profile_id"}` | Session | `422` unknown profile: inline error, picker reverts. No profiles: shows "Add a model profile" linking to Settings |
| Settings → Session → `PATCH /api/sessions/{id}` | `{"approval_mode"}`, `{"title"}` | Session | YOLO needs a confirm first; on error the radio reverts and the alert bar shows the message |
| `AttachmentChips` → backend attachment upload (BE-FR-014) | File | Stored path, size, image flag | Rejected upload: chip turns failed with the backend's message. Route missing (older server): button hidden with a tooltip "This server can't receive files". Network error: chip shows Retry |
| `AttachmentChips` remove → backend attachment delete (BE-FR-029) | Stored path of a ready chip | `204` | Chip is removed from the draft first, whatever the result. Uploading chip: the upload is aborted instead. `404`: already gone, no message. Other error or route missing: toast "Removed from the message. The file stays in the session folder." |
| Message with attachments → `POST /api/sessions/{id}/messages` | `{"text"}` where text = the typed text + `\n\nAttached:\n- <path>` per file | existing | Unchanged; attachments are only paths in the text, so the contract does not change |
| `/api/approvals/{id}/decide` | existing | existing | `409` "Already decided", card updates |
| Deny with reason → `decide` then `/api/agents/{id}/control` | `{"approve": false}`, then `{"action": "resume", "message": "The user denied your <tool> call. Reason: <reason>"}` | Approval, AgentSummary | Deny fails: nothing else is sent. Steer `409` or agent ended: denial stands, composer prefill for main. Held agent: field notes that sending releases the hold |
| `messageQueue` → `POST /api/sessions/{id}/messages` | One queued text at a time | existing | Network error, `5xx` or `409`: entry returns to the composer with the error and Retry; later entries wait |
| "Resume worker" → `/api/agents/{worker_id}/control` | `{"action": "resume"}` on the worker of an interrupted subagent | AgentSummary | `409`: server reason inline |
| `ProfileTest` → `POST /api/model-profiles/{id}/test` | Profile id | `{chat, tool_call}`, each pass, fail with message, or not run | Route missing (`404` for the path or `405`): Test hidden. Unknown profile `404`: profile list refetched. Network error: "Couldn't reach TinyCUA" with Retry |
| `AwaySummary` | Persisted events after `tinycua-seen-<sessionId>` | Linked digest | No relevant events: renders nothing |
| `SessionMenu` → backend session-flag and fork calls (BE-FR-024 to BE-FR-028); Rename → `PATCH /api/sessions/{id}` `{"title"}`; Delete → `DELETE /api/sessions/{id}` | Menu choice | Updated row; Fork opens the new session | Archive refused while agents are live: item disabled with "Stop the running agents first". Move to a project with another workdir: not offered. Any rejection: inline message on the row, menu closes |
| `ProjectDialog` → backend project calls (BE-FR-019 to BE-FR-023) | Name, workdir, defaults | Project | Invalid or missing workdir: field error with the backend's reason. Delete with sessions: refused with the count |
| `ForkContextChip` | Fork context text from the backend | First message = context block + the user's text | Chip removed: first message sent without context; context trimmed by the backend: chip says "Earlier turns trimmed" |

### Backend Dependencies

This design adds nothing to the backend. Routes, fields, limits, storage and error codes are defined only in `src/tinycua-backend/specs/ui-redesign-api/design.md` (requirements cited as BE-FR-nnn). The UI client mirrors those contracts and falls back when they are absent:

| UI piece | Backend requirement | Fallback |
|---|---|---|
| `SessionRail` projects, `SessionMenu`, `ProjectDialog`, `ForkContextChip` | BE-FR-019 to BE-FR-028 | Flat day-grouped list; Rename, Export and Delete only |
| `ContextBar` | BE-FR-009 to BE-FR-011 | Latest `llm.usage` event against the session profile |
| `GoalRevisions` | BE-FR-001 to BE-FR-003 | Page-lifetime goal cache |
| `ScreenTimeline`, step links | BE-FR-004 to BE-FR-008 | `screen.frame` events, capture time only |
| `ProfileTest` | BE-FR-030 to BE-FR-033 | Test hidden; "Fetch models" only |
| `AttachmentChips` | BE-FR-014 to BE-FR-018, BE-FR-029 | Attach button hidden with the reason; without delete, remove only drops the chip |

## Implementation Phases

Each phase ships on its own, keeps the existing test suite green, and starts with failing tests (AGENTS.md feature workflow).

### Phase 1 - MVP: world and supervision

- [x] Token set in `index.css` (light and dark), self-hosted fonts, restyled primitives (`.btn`, `.input`, `.card`, `.markdown`).
- [x] `StatusMark` replaces `StatusBadge` everywhere; greyscale review.
- [x] `SessionRail` (day grouping, live counts, collapse).
- [x] `CallStrip` with status counts, next-approval jump and shortcut, and connection state.
- [x] Agents call-sheet table with `ContextBar` and row actions.
- [x] `GoalRevisions` signature move using client-cached history.
- [x] Worker row above the composer (FR-028).
- [x] Shortcut handler, Esc-to-interrupt and the `?` sheet (FR-032).
- [x] Projects in the rail, session menu, fork chip (FR-038 to FR-042), with the flat-list fallback until the backend additions ship. Flat-list fallback and session menu (open in tab, rename, export, delete) done; projects, pins, unread, archive and fork wait for BE-FR-019 to BE-FR-028.
- [x] Codex-style side panel: tab strip, scoped tabs, new-tab page with search and tiles, expand and toggle, per-session persistence (FR-035 to FR-037); regression pass against the README feature list.
- [x] Runtime behaviour made visible: pause-on-send note and "Paused for your message", message queue, report-turn labels, "Resume worker" routing, interrupted-workers banner (FR-043 to FR-047).
- [x] Approvals: outcome text, deny reason, approvals list with batch approve, steer delivery state, YOLO confirm copy (FR-048 to FR-052).
- [x] Reliability: draft kept on failed send, reconnect notice, cut-result marker, focus stability (FR-053 to FR-056).

### Phase 2 - Onboarding, settings, screen

- [x] First-run view and empty states for every list.
- [x] Settings page with sections (Session with approval mode, Notifications, and the existing settings) and the settings overlay; delete the modal; remove the Ask/YOLO control from the top bar.
- [x] Composer card with model picker (FR-034).
- [x] Attachments: button, drag and drop, paste, chips with remove on hover and focus, upload and delete, and the "Attached:" list in the message (FR-033); hidden with a reason when the server lacks the upload endpoint.
- [x] Background notifications (FR-027) and the session rail filter with pending counts (FR-031).
- [x] Conversation detail setting (FR-030).
- [x] Settings apply-time copy, profile delete confirm, stored-key state and profile connection test (FR-057 to FR-060).
- [x] Away summary and session totals (FR-061, FR-062).
- [x] Screen filmstrip from frame events, expand mode, and step links.
- [x] Responsive sheet below 900 px; read-approve-pause layout below 600 px.

### Phase 3 - Trace and research

- [x] Trace filters, search, per-step tokens and context curve, virtualisation.
- [x] Generation speed readouts (live, per step, per agent, session) and the Settings → Display switch (FR-065, FR-066); browser only.
- [x] Cross-links between Trace, Changes and Screen; fact and task provenance links; copy actions (FR-063, FR-064).
- [x] Diff-line comments routed as steering (FR-029).
- [x] Command palette.
- [x] Adopt the backend additions (Backend Dependencies) by per-response detection once that spec ships; the Phase 1–2 fallbacks stay for older servers. Detection is in place for goal history, frame list, attachments, profile test and context fields; projects, flags and fork stay on the fallback.

## Technical Decisions

1. **Decision**: Call Sheet & Revisions as the visual world. Partly superseded by decision 8 (hybrid with LanguageGUI), which keeps this world's status marks, revisions and context bar.
   - **Reason**: It maps one-to-one onto the runtime's structure (director, departments, scenes, revisions), and its signature move visualises real data (`goal_version`) instead of decorating it. The user chose it on the decision page.
   - **Alternatives Considered**: The Conductor's Score (a strong fit for the trace, but timeline-first is where most agent consoles land); the category standard (familiar but indistinguishable); six catalog challengers, all declined for product clarity, with their disciplines kept as raises.
2. **Decision**: Stay on Tailwind 4 and express the world as `@theme` tokens. No component library.
   - **Reason**: This is the existing stack. The world only touches type, colour, density and one move, so standard elements restyled are enough (rule 001: no speculative dependencies).
   - **Alternatives Considered**: shadcn/ui or Radix (adds dependencies for dialogs and popovers that native `<dialog>` and the popover API cover).
3. **Decision**: Use hash routes for settings instead of adding a router.
   - **Reason**: The app already routes sessions through the hash; one more route does not justify a dependency.
   - **Alternatives Considered**: React Router or TanStack Router.
4. **Decision**: Self-host fonts.
   - **Reason**: The product is local and loopback-only and must work offline. No third-party requests at runtime.
   - **Alternatives Considered**: Google Fonts CDN; system fonts only (loses the screenplay carrier).
5. **Decision**: Virtualise the agent and trace lists only after measuring.
   - **Reason**: Meets the 100-agent and 10k-message criteria without adding complexity before it is needed. A small in-house windowing hook comes first, then a library if that falls short.
   - **Alternatives Considered**: Adding `react-window` up front.
6. **Decision**: Adopt six attention and steering patterns from the Codex app and Claude Code desktop, and only those that work on the existing API.
   - **Reason**: Both products solve the same supervision problem and converge on notifications, a progress row by the composer, comment-to-steer on diffs, view density, status filters and keyboard interrupt. Each maps onto an endpoint TinyCUA already has (`control`, `interrupt`, `approvals`, the event stream).
   - **Alternatives Considered**: Their full drag-and-drop pane grid (more layout than five views need); per-tool "always allow" rules, chunk revert, side questions that do not pause workers, and display take-over (all need runtime or API work; listed as non-goals).
7. **Decision**: Route a diff comment to the change's agent only while it is live; otherwise draft it for the main agent and send nothing.
   - **Reason**: `resume` on an ended agent returns `409`, and a silent redirect to main would start a turn the user did not ask for. A prefilled composer keeps the user in control of what main receives.
   - **Alternatives Considered**: Always sending to main (loses the direct line to the agent that made the change); disabling comments on ended agents (loses the feedback).
8. **Decision**: Hybrid visual base: LanguageGUI for the chat surfaces and type, TinyCUA's own marks, revisions and context bar for runtime data.
   - **Reason**: The user asked for the LanguageGUI kit. Its chat layout and composer match what users know from Codex and Claude, while the Call Sheet pieces carry data the kit has no component for. The kit's blue is darkened to pass AA.
   - **Alternatives Considered**: Replacing the direction fully (loses status marks and revisions as a system); borrowing component layouts only (the user wanted the kit's look).
9. **Decision**: Attachments reach the agent as paths in the message text, using whatever path the backend upload returns.
    - **Reason**: The message API stays unchanged and the agent opens files with its existing tools. Where and how files are stored is the backend's decision (backend design, decision 8).
    - **Alternatives Considered**: Sending image content parts in the message (a runtime change to message handling).
10. **Decision**: The model picker moves into the composer; Ask/YOLO moves to Settings → Session and the settings overlay.
    - **Reason**: The user wants the model choice where they type, as in Codex and Claude. Approval mode is a safety setting that changes rarely, so it belongs in settings with a confirm, while staying visible as a call-strip label.
    - **Alternatives Considered**: Both controls in the composer (makes YOLO a one-click change beside Send); both in the call strip (the current layout).
11. **Decision**: Notifications are opt-in, fire only while the tab is hidden, and are grouped per session.
   - **Reason**: The permission prompt must come from a user action, and duplicate alerts for what is already on screen train users to ignore them.
   - **Alternatives Considered**: Prompting on first load; a service worker with push (unnecessary on a loopback-only server).
12. **Decision**: The side panel is a tab strip of focused views with a new-tab launcher, as in the Codex app.
    - **Reason**: The user asked for a focused, Codex-like side panel. Scoped tabs let a user keep, say, one worker's trace and another's screen side by side in tabs without losing place, and links open where the user expects instead of swapping the whole panel.
    - **Alternatives Considered**: The fixed five-tab switcher (one view per kind, so a link loses the previous context); split panes inside the panel (too dense at 440 px).

13. **Decision**: Projects and session flags are stored by the backend, and Fork copies only the main conversation as context.
    - **Reason**: The user wants projects as environments with a per-session menu like the Claude app, and chose server-side storage so they survive across browsers. The runtime has no projects and must stay unchanged, so the backend keeps them in its own store. A true fork would copy runtime rows; a new session whose first message carries the earlier conversation needs only existing APIs.
    - **Alternatives Considered**: Browser-only storage (lost on another browser); a projects table in the runtime schema (runtime change); copying agent rows for a full fork (runtime writes); leaving Fork out.

## Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Pastel revision colours read as decoration or fail contrast | Medium | Medium | Revision colours are used only on goal blocks; text contrast is checked per tint; the version number is always shown as text |
| Film metaphor leaks into copy and confuses users | Medium | Medium | Product terms in all labels; copy review gate |
| Goal diff needs history the API lacks | High | Medium | Client-side cache in Phase 1; the backend goal history (BE-FR-001) supplies it |
| Provider reports no token usage, so context is unknown | Medium | Medium | Verified that the replayed `llm.usage` events give per-agent context when the provider reports it; otherwise the bar shows "unknown" (the backend spec has an open question on an estimate) |
| A fallback reaches for undocumented runtime internals (tool names, result text) and breaks on a runtime change | Low | Medium | Constraint in the spec: fallbacks use documented API and event payloads only; reviewed in each phase |
| Performance with large traces | Medium | High | Measure first; virtualise; keep reducers pure |
| Redesign regresses existing features | Medium | High | README feature checklist as a regression test; keep component tests and update them alongside |
| Dark theme loses the shell identity | Low | Medium | Dark rail is a deeper ink than the ground; review both themes at every phase |
| Esc interrupts a turn by accident | Medium | Medium | Guarded by overlay and focus checks; the interrupt is shown in the conversation, and the next message continues the session as today |
| Pending-count polling with many sessions | Medium | Low | Poll only on focus and every 30 s, skip the open session, and cap concurrent requests; a backend summary endpoint can replace it later |
| Notifications blocked or unsupported (for example Safari settings) | Medium | Low | The setting explains the state; in-app call strip and rail remain the primary signal |
| A fork and its original share one workdir, so both can edit the same files | Medium | Medium | Fork's menu description says "Same folder as the original"; Changes views are per session, so each shows only its own edits |
| Fork context costs tokens on the first turn | Medium | Low | The backend trims it to a budget and the chip lets the user remove it |
| Many open tabs overflow the strip | Medium | Low | Strip scrolls horizontally with the selected tab kept in view; the new-tab search finds anything already open |
| Users miss that a link opened a new tab | Low | Low | The new or focused tab scrolls into view and briefly takes the `action-soft` fill (static under reduced motion) |
| Worker row crowds the composer on narrow screens | Medium | Low | Below 600 px it collapses to one "N workers" chip that opens the Agents sheet |
| LanguageGUI licence conflict: the website says MIT, while the Figma file carries the BRIX Agency Freebie License with commercial limits and no repackaging | Medium | Medium | Use only adapted tokens and rules in TinyCUA's own UI; never commit the Figma file or its assets; revisit if TinyCUA passes the stated commercial limits |
| Users don't know where attachments are stored | Medium | Low | The chip and sent message show the returned path; Settings → Storage links to the backend README's note on the attachments folder |
| Image attached on a profile without vision | Medium | Low | Warning on the chip; the message still carries the path, so the agent can at least see that the file exists |
| Model changed mid-run and the user expects running agents to switch | Medium | Low | Note under the composer: "Applies from the next turn. Running agents keep their model." |

## Open Decisions

Resolved:

- The profile connection test (FR-060) uses a new backend endpoint, specified as BE-FR-030 to BE-FR-033 in the backend spec.
- Backend additions (goal history, frame list, context size, attachment upload) are a separate backend spec, `src/tinycua-backend/specs/ui-redesign-api/`, not part of this redesign.
- That spec is backend-only and read-only: the TinyCUA agents (`src/tinycua`, `src/tinycua-sdk`) are not changed by it or by this redesign.
- Tracking (2026-12-11): one issue per slice. The first Phase 1 slice is the local bundle `local:web-ui-foundation` (tokens, fonts, primitives, `StatusMark`, `ContextBar`), promoted to a GitHub issue before any push or PR.
- Compare (FR-016) is a follow-up outside this redesign (2026-12-11). The session rail foot holds Settings only.
