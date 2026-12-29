# Web UI

What the TinyCUA web UI looks like and what each view is for. The pictures show
the real UI with an example session.

| View | Use it to |
|---|---|
| [Chat session](#chat-session) | Talk to the main agent and follow a worker's tasks |
| [Choose a model](#choose-a-model) | Select or change the model the agents use |
| [Questions](#questions) | Answer a question from a planning agent |
| [Approvals](#approvals) | Allow or deny a tool call |
| [Agents](#agents) | See every agent, its status and its context use |
| [Trace](#trace) | Read what one agent did, step by step |
| [Changes](#changes) | Review and revert file changes |
| [Settings](#settings) | Set up models, limits and display |

For routes, shortcuts and the code layout, see the
[web UI README](../../src/tinycua-web/README.md).

## Chat session

![Session list on the left, chat with the main agent in the middle, and the Tasks tab on the right](chat_session.png)

- **Left:** your sessions, grouped by day.
- **Middle:** the chat with the main agent. Running workers are listed above
  the message box, where you can pause them.
- **Right:** the side panel. Here the **Tasks** tab shows the worker's goal,
  its tasks with their status, and the facts it found.

## Choose a model

![The model menu open above the message box, listing three model profiles](model_picker.png)

1. Click the model name below the message box.
2. Choose a profile. Each one shows its model, whether it can read images
   (**vision** or **text only**) and its context size.

The choice is for the whole session: the main agent, workers and subagents all
use it. There is no separate model per agent. Agents that are already running
keep their model. The main agent uses the new one from your next message, and
new subagents use it as soon as they start.

You can also choose the model when you create a session. To add a model to the
list, open **Settings → Model profiles → Add profile** (see
[Settings](#settings)).

## Questions

![A question card with two questions, a note on one option, and the Send answer and Skip buttons](questions.png)

A planning agent can ask you up to four questions when something is unclear.

- Choose one option, or several where the card says "Choose any that apply".
- **Add note** adds a note to one option.
- **Your own answer** is for anything the options do not cover.
- **Send answer** needs an answer to every question. **Skip** tells the agent
  to go on without one.

The message box is hidden until every open question is answered or skipped. A
message you had started to write is kept.

## Approvals

![An approval card for a bash command with Approve, Deny and a reason field](approvals.png)

When a tool call needs your permission, the card shows which agent asks and the
exact call. Choose **Approve** or **Deny**; a reason for denying is optional and
is sent to the agent.

## Agents

![The Agents tab with the main agent, a worker and its subagents](agents.png)

Every agent of the session: its role, status, context use and current task.
Subagents are indented below the agent that started them.

## Trace

![The Trace tab with one agent's messages and tool calls](trace.png)

One agent's messages and tool calls. Switch to **Steps** to filter and search
them, or export the session as JSON or JSONL.

## Changes

![The Changes tab with an expanded diff and Revert buttons](changes.png)

The files the agents changed, with a diff and a link to the agent that made each
change. **Revert** undoes one change.

## Settings

![The Settings page with a model profile](settings.png)

Model profiles, limits, web access, storage, notifications and display.
**Test** checks the connection to a model.
