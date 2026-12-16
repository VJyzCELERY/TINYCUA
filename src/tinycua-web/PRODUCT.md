# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Two audiences with equal weight:

- **Solo developer on local models.** Runs TinyCUA on their own machine (or in its Docker image) against a small OpenAI-compatible model, hands the main agent a long-running job, and supervises it: answering approvals, pausing or steering workers, watching the virtual screen, and debugging when a small model goes off track.
- **Researcher / benchmarker.** Evaluates harness behaviour across models and settings: reads traces, compares how workers decomposed a goal, inspects token and context usage, and exports runs (JSON/JSONL) for analysis.

## Product Purpose

TinyCUA is a local, web-based agent harness built for small language models. It decomposes context exposure: a persistent main agent talks to the user and controls long-running workers; inside each worker an Information Digester plans and judges while focused subagents (Fact Finders, Task Analyzer, Task Assessor, Task Executor, Result Reviewer) each see only the goal and their own brief. The web UI is where a person starts sessions, talks to the main agent, supervises that agent tree live, and inspects what happened. Success: the user always knows what every agent is doing and why, can intervene in one step, and can reconstruct any run afterwards.

## Positioning

The harness, not the model, carries the intelligence: small models succeed because each agent sees only a narrow brief. The UI is the one place where that decomposition is visible: goal → worker → task tree → subagent → tool call → file change / screen frame, all linked.

## Operating Context

- Long sessions (minutes to hours) left running while the user does other work, then revisited.
- Live updates arrive over a per-session SSE stream; REST for everything else (see `../tinycua-backend/README.md`).
- Every worker runs in a bubblewrap sandbox; each session has its own Xvfb virtual display.
- Served by `tinycua-server` on loopback; no authentication.

## Capabilities and Constraints

- Sessions: create (title, workdir, model profile, approval mode Ask/YOLO), rename, switch profile/mode, delete.
- Chat with the main agent: streaming turn, reasoning, tool calls (arguments stream before the call starts), worker report cards, inline approve/deny, interrupt.
- Agents: live tree with statuses `pending | running | paused | awaiting_approval | done | failed | cancelled | interrupted`, hold flag; pause, resume (with message), cancel.
- Work: per worker goal (versioned, with summary), task tree with statuses, recorded facts.
- Trace: per-agent message timeline, token usage, JSON/JSONL export.
- Changes: recorded file diffs with revert (conflict-aware).
- Screen: latest frame per agent's virtual display.
- Settings: model profiles (fetch models, vision flag, max context), parallel LLM calls, iteration and fix-round limits, SearXNG, private fetch, retention.
- Stack: React 19, Vite, Tailwind 4, TypeScript, vitest, oxlint. Talks only to the HTTP API.
- Terminology: main agent, worker, Information Digester, Fact Finder, Task Analyzer, Task Assessor, Task Executor, Result Reviewer, goal, task, fact, approval, hold.

## Brand Commitments

Name "TinyCUA". No logo or binding visual identity exists yet.

## Evidence on Hand

No testimonials, benchmarks, or user counts. Real run data comes only from the user's own sessions; any demo data in designs must be labelled synthetic.

## Product Principles

1. Make the decomposition legible: every piece of work traces back to its goal and its agent.
2. Intervention is one step away: approve, pause, steer, cancel without hunting.
3. Live and post-hoc are the same view: what you supervise now is what you debug later.
4. Honest state: never imply progress, success, or certainty the runtime has not reported.
5. Local and lightweight: no accounts, no telemetry, nothing beyond the loopback API.

## Accessibility & Inclusion

Keyboard-operable throughout (existing: Enter/Shift+Enter, Esc, arrow-key tab switching); visible focus; status never conveyed by colour alone; respects `prefers-color-scheme` and `prefers-reduced-motion`.
