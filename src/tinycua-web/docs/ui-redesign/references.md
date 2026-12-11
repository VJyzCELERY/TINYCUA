# UI References: Codex App and Claude Code Desktop

**Last Updated**: 2026-12-11
**For**: `./spec.md` and `./design.md` (TinyCUA web UI redesign)

This note collects patterns from two agent-supervision UIs, OpenAI's Codex app and Anthropic's Claude Code desktop app, and maps them onto the redesign's requirements. It is a reference, not policy. The six recommended additions below were folded into `spec.md` as FR-027 to FR-032 and into `design.md` on 2026-12-11.

The patterns come from the public docs and announcements listed under Sources, read on 2026-12-11. Points marked *(summary)* come from a summarized part of a long page rather than its text and should be checked against the live app.

## What both products optimise for

- **The user as orchestrator of parallel work.** Claude Code's April 2026 desktop redesign was built "to help you run more Claude Code tasks at once". Codex groups threads into projects and isolates parallel agents in git worktrees. TinyCUA's main → worker → subagent tree is the same problem one level deeper: the user supervises a hierarchy, not a list.
- **Attention routing over transcripts.** Both surface "needs you" through notifications, status filters and a progress row instead of making the user scroll. This supports the redesign's call strip (FR-001, FR-002, FR-006).
- **Review in place.** Both put diff, terminal and browser inside the app so review never needs another tool. This supports the work panel (FR-022).

## Pattern catalogue

| Pattern | Codex app | Claude Code desktop | TinyCUA mapping |
|---|---|---|---|
| Session list with status | Threads grouped by project | One sidebar for active and recent sessions; filter by status, project or environment; group by project; auto-archive when the PR merges or closes | Session rail (FR-022). **Add**: a status filter (live / needs you / ended) and per-session "needs you" badges. Auto-archive has no TinyCUA trigger; skip it |
| Progress row above composer | `/goal` shows a goal progress row above the composer with pause, resume, edit and clear | Task list pinned under the latest message | **Adopt** for the main agent: a row above the composer with the active workers' goal summaries and status marks, plus pause/resume. Reuses FR-007 controls |
| Background work list | n/a | Tasks pane lists subagents and background commands; click to read output or stop *(summary)* | Already the Agents table (FR-004). Confirms row actions (FR-007) |
| Context indicator | Not documented | "Context" card with a percentage; `/context` breakdown by category. A reported bug: subagent percentages divided by a fixed 200k window pin at 100% on 1M models | ContextBar (FR-005). **Lesson**: always divide by the agent's own window. The backend spec adds `max_context` per agent for this reason |
| Diff review | Diff pane; inline comments for the agent to address; stage or revert chunks or whole files | Click line counts to open the diff; hover a line and press "+" to comment; Cmd+Enter sends all comments | Changes view. **Adopt**: a comment on a diff line becomes a steering message to the change's agent (`resume` with `message`). Chunk-level revert needs the backend (today `revert` covers a whole change); out of scope |
| Permission prompts | Sandbox by default; prompts for elevated commands; rules can auto-allow | Modes: Manual, Accept edits, Plan, Auto, Bypass; site cards offer Allow once / this session / always | TinyCUA has Ask/YOLO only. Keep the approval cards (FR-006). Per-tool "always allow" would need a backend spec; note it as a possible follow-up |
| Agent screen view | Built-in browser with full view and split view (Cmd+Shift+B); Annotate mode lets the user click or drag on the page and send the note to chat; cloud desktop has "Take over" / "Return control" | Browser pane with screenshots and a dev-server menu | Screen view (FR-010 to FR-012). **Adopt**: split vs. full view maps onto expand mode (FR-012). **Consider**: annotating a frame (drag a box, add a note) to send a steering message with the region. Live take-over of the virtual display is out of scope (needs a VNC-like stream) |
| Long-run notifications | System notifications when a chat needs input or is ready for review; "Prevent sleep while running" | OS notification when a session finishes while the user is in another one *(summary)* | **Gap** in the spec: add opt-in browser notifications for "needs you" (approval pending, worker finished, agent failed) |
| Side questions | A side chat recaps status without interrupting the main chat | Side chat (Cmd+;) reads the thread but does not write back | **Gap**: in TinyCUA, sending a message to main interrupt-pauses the workers. A "status recap without pausing" would need runtime support; record it as a future idea |
| Split sessions | n/a | Option-click opens two sessions side by side | Compare page (FR-016). Confirms side-by-side as a familiar gesture |
| View density | n/a | Normal / Thinking / Verbose view modes, cycled with Ctrl+O | **Adopt** as a conversation density toggle: hide or show reasoning and tool detail. Trace keeps its own filters (FR-013) |
| Keyboard | Commands and shortcuts page; Cmd+Shift+B browser; Cmd+T browser tab | Cmd+/ lists all; Cmd+N new; Ctrl+Tab switch; Cmd+Shift+D diff; Cmd+Shift+B browser; Ctrl+` terminal; Esc stops | Command palette (FR-023). **Adopt**: a shortcut sheet behind `?`, Esc to interrupt main, and single keys for work-panel tabs |
| Pane layout | Diff pane toggled by Cmd+Option+B | Every pane drag-and-drop into a grid; resize edges; pop out to a window | FR-022 keeps one resizable panel. Full grid layout is more than TinyCUA needs; skip it |

## Recommended additions to the redesign

These are the patterns that fill real gaps without new backend work:

1. **"Needs you" notifications** (FR-027). Opt-in browser notifications for pending approvals and failed or finished workers, sent only while the tab is hidden.
2. **Worker progress row above the composer** (FR-028). Active workers' goal summaries with status marks and pause/resume, so supervision is possible without opening the work panel.
3. **Diff-line comment → steer** (FR-029). On the Changes view, a comment on a line is sent as `resume` with `message` to the agent that made the change, or drafted for the main agent if that agent has ended. This reuses the existing control API.
4. **Conversation detail toggle** (FR-030). Normal / Reasoning / Verbose, persisted per browser.
5. **Session rail status filter** with "needs you" badges (FR-031).
6. **Shortcut sheet** (`?`), Esc to interrupt the main agent, and 1–5 for work-panel views (FR-032).

Ideas that need backend or runtime work, kept for later specs: chunk-level revert, per-tool "always allow" rules, a side status question that does not pause workers, frame annotation sent with region coordinates, and live display take-over.

## Not to copy

- Product names, icons, colour palettes or layouts of either app. The redesign keeps its own visual world ("Call Sheet & Revisions"); these products inform interaction patterns only.
- Fixed-denominator context percentages (see the reported Claude Code bug above).
- A full drag-and-drop pane grid: TinyCUA's single work panel is enough for its five views.

## Sources

- [Introducing the Codex app](https://openai.com/index/introducing-the-codex-app/) (OpenAI, 2026-02-02)
- [Codex app features](https://developers.openai.com/codex/app/features), which redirects to the [ChatGPT docs index](https://learn.chatgpt.com/docs/features.md)
- [Codex: computer use](https://learn.chatgpt.com/codex/computer-use.md), [browser](https://learn.chatgpt.com/codex/browser.md), [long-running work](https://learn.chatgpt.com/codex/long-running-work.md)
- [Codex app commands](https://developers.openai.com/codex/app/commands)
- [Claude Code desktop docs](https://code.claude.com/docs/en/desktop)
- [Redesigning Claude Code on desktop for parallel agents](https://claude.com/resources/articles/claude-code-desktop-redesign)
- [Claude Code context window docs](https://code.claude.com/docs/en/context-window.md)
- [Reported bug: subagent context % uses a 200k denominator](https://claudeissues.com/issue/73710-subagent-context-display-uses-200k-denominator-for-1m-context-1m-models-pins-at) (third-party issue mirror)
