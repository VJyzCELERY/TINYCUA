# TinyCUA Web UI Style Guide

**Status**: Draft
**Last Updated**: 2026-12-11
**For**: `./spec.md`, `./design.md`, `./references.md` (TinyCUA web UI redesign)

This is the working style reference for building the redesigned UI: tokens, type, spacing, status marks, components, motion, copy and accessibility in one place. `design.md` is the decision record. When the two disagree, change `design.md` first, then this guide. After the build ships, `DESIGN.md` documents the finished system from the shipped code.

## 0. Basis: LanguageGUI + TinyCUA

The style is a **hybrid**, chosen by the user on 2026-12-11:

- **From LanguageGUI** (a UI kit for LLM chat interfaces; see Sources), the chat-product foundation: the Inter type scale, light grey ground with white rounded cards and soft shadows, message cards with an avatar and name header and an action row, the composer card with a tool row (attach, model, send), the sidebar structure, and a navy dark mode.
- **Kept from TinyCUA's own direction** ("Call Sheet & Revisions" in `design.md`), because they show runtime data a chat kit does not have:
  - printed status marks, never colour alone;
  - goal revision colours, with Courier Prime for goal text;
  - the fixed-length context bar;
  - the rule that the one saturated colour, `action`, marks only what you can press.

**Licence.** The LanguageGUI website says the kit is MIT-licensed. The Figma file itself carries the "BRIX Agency Freebie License":

- **Allowed:** free commercial use below 100,000 users or USD 1,000,000 annual revenue, editing and adapting the design, and using it in apps, with no attribution required.
- **Not allowed:** redistributing the original Figma file, or repackaging it as another UI kit, design system or component library.

This guide records our own adapted tokens and rules for TinyCUA's UI, which the licence allows. It must not export or re-publish the kit's components as a reusable kit. If TinyCUA ever exceeds the commercial limits, the extended licence applies.

**Measured values.** The hex labels printed in the kit's Colors frame do not match several swatches (for example a purple swatch labelled `#DE1F35`), and exact values need Figma Dev Mode, which requires a login. The LanguageGUI-derived values below are therefore read from the rendered file and then adjusted until every text pair passes WCAG AA. Where the kit's own blue fails contrast, this guide says so and uses a darker step.

## 1. Principles

1. **State first, decoration never.** Every colour, mark and motion reports runtime state or marks something you can press.
2. **One saturated colour, and it is pressable.** `action` blue appears only on controls, links, focus, approvals and the "needs you" count.
3. **Never colour alone.** Status is a mark plus text; revisions show their number; near-full context has a label.
4. **Chat feels like a chat product; supervision feels like a tool.** The conversation and composer follow LanguageGUI's soft card style. The work panel (Agents, Tasks, Trace, Changes, Screen) stays dense: tables, 32 px rows, rules.
5. **Honest state.** No spinner without a runtime signal, no success styling before `done`, no invented percentages.
6. **Local and quiet.** Self-hosted fonts, no third-party requests, nothing animates on load.

## 2. Colour

### 2.1 Tokens

Contrast ratios were computed with the WCAG relative-luminance formula. Text needs 4.5:1, and control boundaries and focus need 3:1.

| Token | Light | Dark | Role | Measured contrast |
|---|---|---|---|---|
| `ink` | `#1E2A4A` | `#E6EAF2` | Primary text | L 14.1 on `sheet`, 13.2 on `ground` · D 11.8 / 13.1 |
| `muted` | `#5C6A88` | `#9AA6C2` | Secondary text, timestamps, ended agents | L 5.4 / 5.1 · D 5.8 / 6.5 |
| `ground` | `#F5F7FA` | `#18223B` | App ground (LanguageGUI's light grey; navy in dark) | — |
| `sheet` | `#FFFFFF` | `#1F2A47` | Cards, panels, tables, the composer card | — |
| `sidebar` | `#FFFFFF` | `#151C30` | Session sidebar | Same text tokens as `sheet` |
| `tile` | `#F5F7FA` | `#2A3657` | Selected side-panel tab and new-tab tiles | D `ink` 9.9, `muted` 4.9 on it |
| `rule` | `#E3E7EE` | `#33416A` | Separators between rows and sections only | Decorative, below 3:1 by design |
| `edge` | `#7D89A3` | `#6B7BA3` | Borders of inputs, secondary buttons, the context bar track | L 3.5 / 3.2 · D 3.4 / 3.8 |
| `action` | `#1A6FD6` | `#5AA2FF` | Primary buttons, links, focus, approvals, "needs you" | L 4.6 on `ground` · D 5.4 on `sheet` |
| `on-action` | `#FFFFFF` | `#0F1629` | Text on `action` fills | L 4.9 · D 6.9 |
| `action-soft` | `action` at 10% | `action` at 16% | Selected rows, the active sidebar item, hover on ghost buttons | Fill only |
| `danger` | `#B3261E` | `#FF8A80` | Failed, deny, destructive confirms | L 6.5 · D 6.2 |
| `warn` | `#8A5A00` | `#F2C14E` | Near-full context, interrupted, reconnecting | L 5.9 · D 8.5 |
| `add` | `#1A6E33` | `#6FD08C` | Diff additions only (sign and 12% tint) | Sign on tint L 4.9 · D 6.5 |
| `online` | = `add` | = `add` | The "Online" connection pill only (dot, text, 12% tint) | Text on tint L 4.9 · D 6.5 |

The kit's bright blue (about `#2388FF`) is only 3.5:1 under white text and 3.2:1 on `ground`. It fails for text and button labels, so `action` uses the darker `#1A6FD6` of the same hue. `#2388FF` is not used.

### 2.2 Usage rules

- `rule` separates content; every control boundary uses `edge`.
- `action` is never decorative: no blue headings, icons, charts or backgrounds that cannot be pressed. Links are `action` and underlined.
- `danger` and `warn` always come with a mark or text.
- Ended agents recede to `muted` text, and their mark keeps its colour.
- Dark mode is navy, not black, and never uses pure white text.

### 2.3 Elevation (from LanguageGUI's shadow scale)

| Level | Light | Dark | Use |
|---|---|---|---|
| `shadow-sm` | `0 1px 2px rgb(16 24 40 / 0.06)` | none, 1 px `rule` border instead | Message cards, cards in the work panel |
| `shadow-md` | `0 4px 12px rgb(16 24 40 / 0.08)` | `0 4px 12px rgb(0 0 0 / 0.32)` | Composer card |
| `shadow-lg` | `0 12px 32px rgb(16 24 40 / 0.14)` | `0 12px 32px rgb(0 0 0 / 0.48)` | Dialogs, the command palette, popovers, the settings overlay |

Tables and the work panel use no shadows; they rely on `rule`.

### 2.4 Revision colours (goal versions only)

These are TinyCUA's own and unchanged. They are used only on goal blocks and version chips, with only `ink` text on top (`muted` fails on every tint except white).

| Version | Name | Light tint | `ink` on tint | Dark: 18% tint on `sheet` | Dark `ink` on tint |
|---|---|---|---|---|---|
| v0 | White | `#FFFFFF` | 14.1 | `#475068` | 6.7 |
| v1 | Blue | `#BFD7F2` | 9.6 | `#3C4966` | 7.5 |
| v2 | Pink | `#F6C6D0` | 9.4 | `#464660` | 7.6 |
| v3 | Yellow | `#F7E58A` | 11.1 | `#464C53` | 7.2 |
| v4 | Green | `#C8E6B5` | 10.4 | `#3D4C5B` | 7.3 |
| v5 | Goldenrod | `#E9B949` | 7.7 | `#434447` | 8.1 |
| v6 | Buff | `#EAD9B5` | 10.2 | `#444A5B` | 7.3 |
| v7 | Salmon | `#F4B6A0` | 8.1 | `#454357` | 7.9 |
| v8 | Cherry | `#E58C9A` | 5.8 | `#433C56` | 8.6 |

In light mode the tint fills the goal band; in dark mode the full colour is a 4 px leading edge over the 18% tint. Past v8 the sequence wraps as "Double Blue" and so on. The version number is always printed as text.

### 2.5 Code and diffs

Code sits on `ground` inside a `sheet` card, in the system monospace stack. Diff additions get an `add` `+` sign and a 12% `add` tint; deletions get a `danger` `−` sign and a 10% `danger` tint, with `ink` text throughout. Syntax highlighting uses keywords `action`, strings `warn`, comments `muted` italic, and everything else `ink`.

## 3. Typography

### 3.1 Families

| Use | Family | Weights | Source |
|---|---|---|---|
| UI, chat, tables | **Inter** | 400, 600, 800 (LanguageGUI's Regular, Semi Bold, Extra Bold) | LanguageGUI; self-hosted WOFF2 |
| Goals, briefs, task descriptions, worker-row summaries | **Courier Prime** | 400, 700 | TinyCUA signature; self-hosted |
| First-run heading only | **DM Serif Display** | 400 | LanguageGUI's display face; self-hosted; nowhere else |
| Code, diffs, tool arguments, ids | `ui-monospace, SFMono-Regular, Menlo, monospace` | system | — |

The UI font stack is `Inter, system-ui, -apple-system, "Segoe UI", sans-serif`. Inter replaces Atkinson Hyperlegible Next from the earlier draft of `design.md`.

### 3.2 Scale (LanguageGUI steps)

| Token | Kit style | Size / line height | Use |
|---|---|---|---|
| `text-xs` | — | 12 / 16 | Timestamps, chip counts, table meta |
| `text-sm` | Paragraph Small | 14 / 21 | Work-panel tables, tool cards, call strip, sidebar |
| `text-base` | Paragraph Default | 16 / 24 | Chat messages, the composer, forms |
| `text-lg` | Paragraph Large | 18 / 27 | Goal body (Courier), dialog lead text |
| `heading-1` | Display 1 | 14 / 18, 600 | Table headers, card titles |
| `heading-2` | Display 2 | 16 / 20, 600 | Panel titles |
| `heading-3` | Display 3 | 18 / 22, 600 | Settings section titles |
| `heading-4` | Display 4 | 20 / 25, 600 | Page titles |
| `display` | Display 8 | 48 / 60, DM Serif Display | First-run heading only |

Rules:

- Use tabular numbers for counts, tokens and times.
- Labels are sentence case.
- Truncate ids, titles and paths with an ellipsis and show the full value on hover and focus.
- Chat and goal text run at most 72 characters per line.

## 4. Space, Layout and Shape

- **Spacing (4 px base):** 4, 8, 12, 16, 24, 32, 48.
- **Shell:**
  - Session sidebar: 256 px (collapsed 56 px; below 600 px a drawer over the page).
  - Call strip: 52 px.
  - Conversation column: max 760 px, centred.
  - Work panel: 560 px by default (min 560 px so the Agents table's columns never collide, max 60% of the window; width persisted). Where 60% of the window is narrower, the Agents table keeps a 544 px minimum and scrolls sideways.
- **Breakpoints:** at 900 px and up, the full layout; from 600 to 899 px, the work panel becomes a sheet; below 600 px, read, approve and pause only. Always a 16 px side gutter and no horizontal page scroll.
- **Rows:** 32 px comfortable, 28 px compact; tree indent 16 px per level.
- **Radius:**

| Element | Radius |
|---|---|
| Buttons, inputs, chips, badges | 8 px |
| Message cards, work-panel cards, dropdowns | 12 px |
| Composer card, dialogs, command palette | 16 px |
| Avatars, the send button in its icon form | full |

## 5. Status Marks (TinyCUA)

10 px inline SVG in `currentColor`, always paired with a text label in tables and lists. Task and approval statuses reuse the agent marks below. Where no visible label fits, the label is visually hidden and the mark is `aria-hidden`.

| Status | Mark | Colour | Label |
|---|---|---|---|
| pending | hairline ring | `muted` | Pending |
| running | half-filled ring, one turn per 2 s | `ink` | Running |
| awaiting_approval | filled disc | `action` | Needs you |
| paused / hold | ring with vertical bar | `ink` | Paused / Held |
| done | filled disc | `ink` | Done |
| failed | ring with a cross | `danger` | Failed |
| cancelled | struck-through ring | `muted` | Cancelled |
| interrupted | broken ring | `warn` | Interrupted |
| in_progress (task) | half-filled ring, one turn per 2 s | `ink` | In progress |
| approved (approval) | filled disc | `ink` | Approved |
| denied (approval) | ring with a cross | `danger` | Denied |
| skipped (task) | struck-through ring | `muted` | Skipped |
| unknown | hairline ring | `muted` | the raw status |

Marks must stay distinguishable in greyscale. Under reduced motion the running mark is static.

## 6. Components

### 6.1 Buttons

| Variant | Look | Use |
|---|---|---|
| Primary | `action` fill, `on-action` text, 8 px radius | One per region: Send, Approve, Save, Create |
| Secondary | `sheet` fill, 1 px `edge`, `ink` text | Everything else |
| Ghost | no border, `ink` or `muted` text, `action-soft` hover | Row actions, message actions, composer tools |
| Danger | 1 px `danger`, `danger` text; filled only in a confirm dialog | Deny, Cancel agent, Delete, Revert |

Heights are 36 px by default, 28 px small, and 32 px square for icon buttons. Every icon-only button has an `aria-label` and a tooltip. Disabled controls are at 50% opacity and say why.

### 6.2 Inputs and focus

Inputs are 36 px tall with a `sheet` fill, a 1 px `edge` border and an 8 px radius. Labels sit above, and errors below in `danger` with `aria-invalid` and `aria-describedby`. Focus everywhere is a 2 px `action` outline with a 2 px offset.

### 6.3 Composer card (LanguageGUI prompt box)

```text
┌──────────────────────────────────────────────────────────────────┐
│ [▣ screenshot.png ×] [▤ notes.md ×]                              │  ← attachment chips (only when present)
│ Ask the main agent…                                              │  ← textarea, 1–8 lines, then scrolls
│                                                                  │
│ [📎] [Qwen 3 8B · local ▾]                             (↑)  │  ← tool row
└──────────────────────────────────────────────────────────────────┘
```

- **Card:** `sheet`, 16 px radius, `shadow-md` (in dark mode a 1 px `rule` border instead), 12 px inner padding, sitting at the foot of the conversation column. The worker row sits directly above it.
- **Textarea:** borderless inside the card, `text-base`. The placeholder reads "Ask the main agent…". Enter sends and Shift+Enter adds a new line.
- **Attach button:** a 32 px ghost icon button with a paperclip and `aria-label="Attach files"`. It opens the file picker. Dropping files on the card and pasting images also attach.
- **Attachment chips:** above the textarea, 28 px, 8 px radius, `ground` fill. Each shows a file-type icon (or a 20 px thumbnail for an image), the name truncated to 24 characters and the size.
  - **Remove on hover:** hovering a chip, or focusing it with the keyboard, reveals a 20 px round × button over its top-right corner (`sheet` fill, `rule` border, `shadow-sm`, `muted` icon turning `danger` on hover), with `aria-label="Remove <file name>"` and the tooltip "Remove". It is always shown on touch screens and while the chip is uploading or failed. The button's hit area is 28 px even though it draws at 20 px.
  - **Chip menu:** right-clicking a chip, or pressing Shift+F10 on a focused chip, opens a small menu: Remove (⌫), Open preview, and, once uploaded, Copy path. Delete or Backspace on a focused chip also removes it.
  - Removing a chip takes it out of the draft at once and focus moves to the next chip, or to the textarea when none is left. A ready chip's stored file is deleted in the background (FR-033); if that fails the chip is still gone and a quiet toast says "Removed from the message. The file stays in the session folder." Removing an uploading chip cancels its upload.
  - An uploading chip shows its progress as text ("Uploading 40%").
  - A failed chip turns `danger`, shows the reason and offers Retry.
  - An image chip on a profile without vision gets a `warn` note: "This model can't view images; the agent gets the file path only."
- **Model picker:** a ghost dropdown button showing the profile name and model, for example "Qwen 3 8B · local". Its menu lists the profiles with model, vision flag and `max_context`, plus a final "Manage profiles…" entry that opens Settings.
  - Choosing a profile changes the session's model.
  - A one-line note under the card says: "Applies from the next turn. Running agents keep their model."
- **Send / Stop:** one 36 px round button on the right. Idle, it is Send: an up arrow on an `action` fill. While the main turn runs it turns into Stop: a filled square on an `ink` fill (so `sheet` in dark mode), and Esc does the same. The fill eases and the icons cross-fade and scale over 200 ms, and it turns back into Send when the turn ends. Enter still queues a message during a run. A click within 400 ms of the swap is ignored, so a double-click on Send never stops the turn it started. Send is disabled (40% opacity) while the text is empty and no attachment is ready, and while any upload is in progress.
- **Ask/YOLO is not in the composer.** It lives in Settings → Session (FR-020), and the call strip shows it only as a read-only label.

### 6.4 Messages (Claude and Codex-style conversation)

- **User messages:** a right-aligned `tile` bubble, at most 80% of the column wide, with a 16 px radius (6 px on the bottom-right corner). No avatar or name header. A queued message says "sending…" under the bubble, next to the copy button. A sent message's hover row holds Copy and Edit. Edit turns the bubble into a text box holding the message across the column (Enter sends, Escape cancels), so sending it unchanged is a resend. It says that later replies are removed and changed files restored, and sends through the rewind endpoint.
- **Assistant messages:** plain `ink` text on the page, aligned left. No card, avatar or name header; the agent name is in the accessible label only. A turn that answers a worker report starts with a `muted` "Report on worker" line.
  - Reasoning is a collapsible `muted` italic block.
  - Tool calls are one-line rows with a mark, tool name and preview, expandable.
  - The action row at the foot holds ghost icon buttons (copy), revealed on hover and focus and always shown on touch.
- **Worker report cards:** the worker's status mark, its title, and the goal summary in Courier Prime.
- **Approval cards:** a `sheet` card with a 2 px `action` border, the only 2 px border in the app. Header "Needs you · <tool>", with the requesting agent and its task. The arguments show in a code block. Approve (primary) and Deny (danger) are reachable by keyboard.
- **Attachments in a sent message:** the same chips, read-only: no × on hover and no Remove in the menu, because the agent may already have read the file. Clicking one opens the file in the Changes view's file viewer, or an image in a lightbox.

### 6.5 Session sidebar (projects and session menu)

```text
PROJECTS                         ≡  +     ← header: filter menu, New project
▾ tinycua                    ●   +  ⋯     ← project row (needs-you mark)
    📌 Login bug repro       2m      ⋯    ← pinned session
  • Refactor runner          1h      ⋯    ← unread mark
    Docs pass                 3d
▸ scratch
```

- **Header:** "Projects" in `muted` `text-xs` 600 uppercase, then a filter button (All, Needs you, Live, Ended, Archived as a menu with checkmarks) and "New project" (+), both 32 px ghost icon buttons. The primary "New session" button is replaced by each project's "+".
- **Project row:** 36 px, chevron, name in `text-sm` 600, and a trailing mark: the `action` disc when anything needs the user, else the running mark when agents are live. "+" and "⋯" appear on hover and focus. A missing folder shows "Folder missing" in `warn` under the name.
- **Session row:** 36 px, indented 16 px under its project: a status mark, the title (truncated), relative time in `muted` `text-xs`, and the pending count as an `action` badge. Pinned rows show a 12 px pin before the title, and unread rows a 6 px `action` dot with the title in 600. "⋯" appears on hover and focus.
- **Active row:** `action-soft` fill with `ink` text.
- **Session menu:** a popover with `shadow-lg`, 12 px radius, 8 px padding and a minimum width of 240 px. Items are 36 px rows in `text-base` with the shortcut letter right-aligned in `muted`. Groups are separated by `rule` lines:
  1. Open in new browser tab;
  2. Pin, Mark as unread, Rename, Fork;
  3. Move to project ›, Export ›;
  4. Archive, Delete.
  
  Delete is `danger` text with ⌫. A disabled item stays in `muted` and shows its reason as a second line. Submenus open to the right, or to the left near the window edge. The menu is a `menu` with `menuitem`s, arrow keys move, letters trigger their item, and Esc closes and returns focus to "⋯".
- **Rename:** the title becomes an input in the row. Enter saves, Esc cancels, and an empty title is refused inline.
- **Fork:** the menu item has a second line, "New session with this conversation as context · same folder". The new session opens with a composer chip "Forked from <title>" (`ground` fill, 8 px radius, ×), plus "· earlier turns trimmed" when that applies.
- **Delete confirm:** a danger dialog, "Delete "<title>"? Its agents stop and its history is removed. This can't be undone.", with Delete (danger, filled) and Cancel (focused by default).
- **Foot:** Settings. (Compare is a follow-up outside this redesign.)
- **Toggle:** the first button of the header, a sidebar icon (a window with a left column, filled while open) with `aria-expanded`. It reads "Collapse sidebar", "Expand sidebar" or, in the drawer, "Close sidebar". ⌘B / Ctrl+B does the same from anywhere.
- **Icons:** New session is a compose glyph (a square with a pencil out of its corner). The filter, shown only in the expanded sidebar, is a funnel with a 6 px `action` dot while a filter other than All is on; it is never the same glyph as the toggle.
- **Collapsed** to 56 px, the sidebar keeps the toggle in the same place and shows actions, not sessions: New session, a needs-you button (the awaiting mark and the total pending count) that opens the first session waiting for the user, and Settings at the foot. Hiding the sessions keeps "something needs you" visible.
- **Below 600 px** the sidebar is a drawer over a `scrim` at 40%. The call strip shows "Open sidebar" only while it is closed. Opening moves focus to "Close sidebar"; Esc, a tap on the scrim or choosing a session closes it, and focus returns to "Open sidebar". While open it blocks the page shortcuts, so Esc never interrupts the agent.

### 6.6 Call strip

One 52 px line on `sheet` with a bottom `rule`. It holds:

- the session title in `heading-2`;
- the model as a read-only label (it changes in the composer);
- the Ask/YOLO label, which opens Settings → Session;
- the status counts as ghost buttons with a mark, number and label;
- the connection state: "Online" as an `online` pill with a dot, "Reconnecting…" in `warn`, or "Offline" in `danger`.

In YOLO mode the label reads "YOLO: tools run without asking" in `warn`, so the risk stays visible.

### 6.7 Side panel (Codex-style tabs, TinyCUA views)

The panel shows one focused view at a time on `sheet`, with a 1 px `rule` on its leading edge and no shadow.

```text
┌────────────────────────────────────────────────┐
│ [▤ Agents ×] [≡ Trace · W·3fa1 ×] [+]          │  ← 52 px header
├────────────────────────────────────────────────┤
│ focused view                                   │
└────────────────────────────────────────────────┘
```

- **Header:** 52 px, aligned with the call strip.
  - **Tab strip:** pill tabs, 36 px tall, 12 px radius. Each tab has a 16 px kind icon, its label in `text-sm` 600, and a × close button that shows on hover, focus and the selected tab.
  - The selected tab has a `tile` fill with `ink` text and its × always shown; other tabs have no fill and `muted` text, with `action-soft` on hover. The fill is a weak cue on its own (1.2:1 against `sheet` in dark mode), so selection is also carried by the text colour, the visible ×, and `aria-selected`. Measured on `#2A3657`: `ink` 9.9, `muted` 4.9.
  - A scoped tab shows its scope after a middle dot ("Trace · W·3fa1", "Changes · app.py"), truncated at 24 characters with the full name in the tooltip.
  - "+" is a 32 px ghost icon button after the last tab, labelled "New tab". The strip scrolls horizontally and keeps the selected tab in view.
- **Keyboard:** the strip is a `tablist`. Arrow keys move between tabs, Delete or Backspace on a focused tab closes it, and the 1–5 keys open or focus a tab of that kind.
- **New-tab page:**
  - **Search:** a 56 px pill (full radius) on `ground` with `shadow-sm` in light mode, a 20 px search icon and the placeholder "Search agents, tasks or files" in `muted` `text-base`. It sits a third of the way down the panel. Results replace the tiles as a list grouped by kind (Agents, Tasks, Files), with the status mark where one applies; Enter opens the first.
  - **Open:** a `heading-1` label in `muted`, with a "⋯" ghost button on the right holding "Close all tabs" and "Reset panel".
  - **Tiles:** 96 px tall, 16 px radius, `tile` fill and no border. Each has a 20 px icon top-left and the kind name in `text-base` bottom-left. They sit in a grid of `minmax(120px, 1fr)` columns with a 12 px gap. Hover gives the `action-soft` fill and focus the standard ring. The order is Agents, Tasks, Trace, Changes, Screen.
- **Hidden:** the call strip's panel button is the only toggle. The panel eases its width to nothing (250 ms open, 200 ms close, `ease-standard`); below 900 px the full-screen sheet slides off to the right instead. It stays mounted but `inert` while hidden, and resizing by drag never animates. That button (a window with a right column, filled while open) shows the number of needs-you approvals as a badge, so hiding the panel never hides that something needs the user.
- Tab icons are inline SVG, 16 px, 1.5 px stroke: Agents (a people outline), Tasks (a checklist), Trace (stacked lines), Changes (a ± square), Screen (a monitor).
- **Agents table:** columns are agent (mark, role, 8-character id suffix, indent), status, context bar, current task and actions. The header is sticky, and actions show on hover and focus.
- **Speed readout:** tabular figures in `text-sm` `muted`, always shown as an estimate, for example "≈ 42 t/s", with the tooltip "Estimated in your browser from stream timing". The live readout updates at most once per second and never animates. In trace steps it sits after the token count. Calls not watched live show "—" with the tooltip "Speed is only measured while this page is open".
- **Context bar:** a fixed 64 px track with a 1 px `edge` outline and an `ink` 60% fill.
  - From 80% the fill turns `warn` and the label "Near full" appears.
  - Over 100% the bar is full with a `danger` notch and "Over by N tokens".
  - With no usage reported, it shows an empty track labelled "~%", with the tooltip "No token usage reported yet".
  - The exact value ("27.5k / 32.8k tokens, 84%") is its accessible name.
- **Goal revisions:** a revision band and the header "Rev N · Colour · time". The body is Courier Prime `text-lg`, with a 700-weight `*` in the left margin on changed lines. Version chips form the history.
- **Diff view:** line numbers in `muted` and the `+` / `−` signs. Hovering or focusing a line shows a "+" in the gutter that opens an inline comment box (composer style, without the tool row).
- **Screen filmstrip:** 80 × 50 px thumbnails with their capture time. The selected one has a 2 px `action` outline, and pruned frames show a hatched placeholder labelled "Pruned".

### 6.8 Settings page and overlay

- **Settings page** (`#/settings/<section>`): a left section list (Session, Model profiles, Limits, Web access, Storage, Notifications, Display) and the form on the right on `sheet` cards.
  - **Session** holds the open session's title, its approval mode (Ask / YOLO as a two-option radio group with one-line explanations), and the workdir as read-only text.
  - **New session defaults** sit in the same section: the default profile and the default approval mode.
  - **Display** holds one switch, "Show generation speed (tokens/s)", on by default, with the line "Hides speed readouts everywhere. Token counts stay." It applies at once.
- **Settings overlay:** the same Session section in a 480 px side sheet with `shadow-lg`, opened from the call strip's mode label without leaving the conversation. Esc closes it and returns focus to the label.
- **Switching to YOLO** asks for confirmation once per session: "Tools will run without asking you. Continue?" (danger confirm).

### 6.9 Dialogs, palette, alerts, empty states, icons

- **Dialogs:** native `<dialog>`, max 560 px, 16 px radius, `shadow-lg`. Esc closes them and focus returns to the opener.
- **Command palette:** 640 px wide, grouped results, with shortcuts right-aligned in `muted`.
- **Alert bar:** one line under the call strip. It never auto-hides an error.
- **Empty states:** one `text-base` sentence saying what the thing is, one `text-sm` sentence saying how it will appear, and an optional action. No illustrations.
- **Icons:** inline SVG, 16 px (20 px in the composer tool row), 1.5 px stroke, `currentColor`, always with text or an `aria-label`. No icon library and no product logos.

## 7. Motion

- 150 ms for hover and press, 200 ms for panels, sheets and an arriving approval, with `cubic-bezier(0.2, 0, 0, 1)`.
- Only state changes move: an approval arriving, a row's status changing (a 1 s `action-soft` flash), sheets opening, an attachment chip appearing, the running mark.
- The sidebar's width eases over 200 ms between its two forms and the new content fades in over 180 ms. The narrow-screen drawer slides in over 250 ms and out over 200 ms while the scrim fades.
- Nothing animates on load. Under `prefers-reduced-motion` everything is instant and the running mark is static.

## 8. Copy and Voice

- **Product terms:** main agent, worker, Information Digester, Fact Finder, Task Analyzer, Task Assessor, Task Executor, Result Reviewer, goal, task, fact, approval, hold, model profile. No film-set words in the UI; "Rev 2" and colour names are allowed for goal versions.
- **Buttons:** sentence-case verbs, such as "Attach files", "Approve", "Resume with message", "Manage profiles…".
- **Honest state:** for example "No token usage reported", or "Uploaded as notes.md" followed by the path the server returned.
- **Errors** say what happened and what to do, without stack traces or internal paths. Example: "File is over 10 MB. Attach a smaller file or copy it into the workdir."
- **Numbers:** tokens as `27.5k`, with exact values in tooltips; relative times under an hour, absolute after.

## 9. Accessibility Checklist

- [ ] Everything is keyboard-operable in a logical order, with a visible `:focus-visible` ring.
- [ ] Text ≥ 4.5:1 and control boundaries ≥ 3:1 in both themes (section 2).
- [ ] No state by colour alone: status marks, revision numbers, near-full labels, diff signs, failed attachment chips.
- [ ] The attach button, model picker and every chip × have accessible names. The chip × is reachable by keyboard focus, not only by hover. The file picker is reachable without drag and drop. Upload progress is announced politely.
- [ ] Live regions: polite for count changes and new approvals; `role="alert"` for errors.
- [ ] Hit targets ≥ 24 × 24 px, and 32 px for primary actions on touch.
- [ ] Reduced motion and colour scheme are respected, and the theme toggle overrides the system.
- [ ] Shortcuts never fire while typing, except Enter and Esc in the composer.

## 10. Implementation Notes

- Tokens go in `src/index.css` under `@theme` as `--color-*`, `--radius-*` and `--shadow-*`, swapped in the `.dark` scope. Components use the generated utilities. No raw hex values or Tailwind palette colours appear in components.
- Inter, Courier Prime and DM Serif Display are self-hosted from `public/fonts/` with `font-display: swap`.
- The existing `.btn`, `.input`, `.card`, `.label`, `.code-block` and `.markdown` classes are restyled in place first.
- Status marks live in one `StatusMark` component. A new status gets a row in section 5 before it gets code.
- Do not copy or bundle the LanguageGUI Figma file or its exported assets into the repository (see the licence in section 0).

## 11. Do and Don't

| Do | Don't |
|---|---|
| Use the darker `action` `#1A6FD6` for blue text and fills | Use the kit's `#2388FF` for text or button labels (3.5:1) |
| Keep the chat soft (cards, shadows) and the work panel dense (tables, rules) | Put shadows on tables or rows |
| Pair every mark and colour with text | Rely on a coloured dot or tint |
| Keep revision colours on goal blocks | Reuse them for tags, charts or diffs |
| Put the model picker and attach button in the composer's tool row | Put Ask/YOLO in the composer |
| Adapt the kit's look into TinyCUA tokens | Re-publish the kit's components or Figma file |

## Sources

- LanguageGUI Figma file "LanguageGUI — A UI Kit for LLMs (Community)", the Basic Styles, UI Examples and License pages, viewed 2026-12-11: https://www.figma.com/design/7DvQ69xGwLezCF4rP1bmwy/
- LanguageGUI website (MIT claim, contents): https://www.languagegui.com/
