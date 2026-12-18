import { describe, expect, test } from 'vitest'
import type { AgentSummary, StreamEvent } from '../api/types'
import { agentTree, initialSessionState, openQuestions, sessionReducer, statusCounts, type SessionState } from './session'

let nextSeq = 1
function ev(
  type: string,
  payload: Record<string, unknown>,
  agent: string | null = 'm1',
  seq: number | null = nextSeq++,
): StreamEvent {
  return { seq, session_id: 's1', agent_run_id: agent, type, payload, created_at: 0 }
}

function agent(id: string, role: string, parent: string | null = null): AgentSummary {
  return {
    id,
    parent_id: parent,
    worker_id: null,
    role,
    status: 'running',
    hold: false,
    title: null,
    result: null,
    error: null,
    created_at: 0,
    ended_at: null,
    sandbox_dir: null,
  }
}

function apply(events: StreamEvent[], state: SessionState = initialSessionState()) {
  return events.reduce((s, event) => sessionReducer(s, { type: 'event', event }), state)
}

describe('agent tree', () => {
  test('builds the tree from agent.created and agent.status events', () => {
    // Condition: main, an Information Digester under it and a Task Executor under the Information Digester.
    // Expected: main is recorded, nesting follows parent_id, status/hold update.
    const state = apply([
      ev('agent.created', { ...agent('m1', 'main') }, 'm1'),
      ev('agent.created', { ...agent('d1', 'information_digester', 'm1') }, 'd1'),
      ev('agent.created', { ...agent('e1', 'task_executor', 'd1') }, 'e1'),
      ev('agent.status', { status: 'paused', hold: true }, 'd1'),
    ])
    expect(state.mainId).toBe('m1')
    expect(state.agents.d1.status).toBe('paused')
    expect(state.agents.d1.hold).toBe(true)
    const tree = agentTree(state.agentOrder.map((id) => state.agents[id]))
    expect(tree).toHaveLength(1)
    expect(tree[0].agent.id).toBe('m1')
    expect(tree[0].children[0].agent.id).toBe('d1')
    expect(tree[0].children[0].children[0].agent.id).toBe('e1')
  })

  test('a snapshot merges agents without duplicating order', () => {
    const state = sessionReducer(
      apply([ev('agent.created', { ...agent('m1', 'main') }, 'm1')]),
      { type: 'agents', agents: [agent('m1', 'main'), agent('w1', 'information_digester', 'm1')] },
    )
    expect(state.agentOrder).toEqual(['m1', 'w1'])
  })
})

describe('chat stream', () => {
  test('appends content and reasoning deltas per agent', () => {
    // Condition: ephemeral deltas (seq null) for main and for a worker.
    // Expected: each agent's text accumulates in its own live buffer.
    const state = apply([
      ev('agent.created', { ...agent('m1', 'main') }, 'm1'),
      ev('llm.delta', { kind: 'reasoning', delta: 'think ' }, 'm1', null),
      ev('llm.delta', { kind: 'reasoning', delta: 'hard' }, 'm1', null),
      ev('llm.delta', { kind: 'content', delta: 'Hel' }, 'm1', null),
      ev('llm.delta', { kind: 'content', delta: 'lo' }, 'm1', null),
      ev('llm.delta', { kind: 'content', delta: 'worker' }, 'w1', null),
    ])
    expect(state.live.m1).toEqual([{ kind: 'text', content: 'Hello', reasoning: 'think hard' }])
    expect(state.live.w1).toEqual([{ kind: 'text', content: 'worker', reasoning: '' }])
  })

  test('a non-main agent streams text and tool calls into its own buffer', () => {
    // Condition: a worker streams text, runs a tool, then finishes.
    // Expected: its buffer interleaves text and the finished tool; main untouched;
    // its settle counter bumps once it stops; a sync for it clears only its buffer.
    let state = apply([
      ev('agent.created', { ...agent('m1', 'main') }, 'm1'),
      ev('agent.created', { ...agent('w1', 'task_executor', 'm1') }, 'w1'),
      ev('llm.delta', { kind: 'content', delta: 'Editing' }, 'w1', null),
      ev('tool.started', { call: { id: 'c9', name: 'edit', arguments: { path: 'x' } } }, 'w1'),
      ev('tool.finished', { call: { id: 'c9', name: 'edit' }, result: 'ok' }, 'w1'),
      ev('llm.delta', { kind: 'content', delta: 'main' }, 'm1', null),
      ev('agent.status', { status: 'done', hold: false }, 'w1'),
    ])
    expect(state.live.w1).toEqual([
      { kind: 'text', content: 'Editing', reasoning: '' },
      { kind: 'tool', id: 'c9', name: 'edit', arguments: { path: 'x' }, result: 'ok' },
    ])
    expect(state.settled.w1).toBe(1)
    expect(state.settled.m1).toBeUndefined()
    state = sessionReducer(state, { type: 'synced', agentId: 'w1' })
    expect(state.live.w1).toEqual([])
    expect(state.live.m1).toEqual([{ kind: 'text', content: 'main', reasoning: '' }])
  })

  test('tool calls interleave with text and receive their results', () => {
    const state = apply([
      ev('agent.created', { ...agent('m1', 'main') }, 'm1'),
      ev('llm.delta', { kind: 'content', delta: 'Looking' }, 'm1', null),
      ev('tool.started', { call: { id: 'c1', name: 'read', arguments: { path: 'a' } } }),
      ev('tool.finished', { call: { id: 'c1', name: 'read' }, result: 'data' }),
      ev('llm.delta', { kind: 'content', delta: 'Done' }, 'm1', null),
    ])
    expect(state.live.m1).toEqual([
      { kind: 'text', content: 'Looking', reasoning: '' },
      { kind: 'tool', id: 'c1', name: 'read', arguments: { path: 'a' }, result: 'data' },
      { kind: 'text', content: 'Done', reasoning: '' },
    ])
    expect(state.changesVersion).toBe(1)
  })

  test('streamed tool-call arguments build drafts that tool.started replaces', () => {
    // Condition: two tool calls stream their arguments, then both start; the
    // second has no provider call id, so its start carries a different id.
    // Expected: drafts accumulate by index after the text; each tool.started
    // replaces its draft in place (by id, else the first remaining draft).
    let state = apply([
      ev('agent.created', { ...agent('m1', 'main') }, 'm1'),
      ev('llm.delta', { kind: 'content', delta: 'Writing' }, 'm1', null),
      ev('llm.tool_delta', { index: 0, id: 'c1', name: 'write', delta: '' }, 'm1', null),
      ev('llm.tool_delta', { index: 1, id: null, name: 'read', delta: '' }, 'm1', null),
      ev('llm.tool_delta', { index: 0, id: 'c1', name: 'write', delta: '{"path":' }, 'm1', null),
      ev('llm.tool_delta', { index: 1, id: null, name: 'read', delta: '{}' }, 'm1', null),
      ev('llm.tool_delta', { index: 0, id: 'c1', name: 'write', delta: '"a"}' }, 'm1', null),
    ])
    expect(state.live.m1).toEqual([
      { kind: 'text', content: 'Writing', reasoning: '' },
      { kind: 'draft', index: 0, id: 'c1', name: 'write', args: '{"path":"a"}' },
      { kind: 'draft', index: 1, id: null, name: 'read', args: '{}' },
    ])
    state = apply([ev('tool.started', { call: { id: 'c1', name: 'write', arguments: { path: 'a' } } })], state)
    expect(state.live.m1[1]).toEqual({ kind: 'tool', id: 'c1', name: 'write', arguments: { path: 'a' } })
    state = apply([ev('tool.started', { call: { id: 'u9', name: 'read', arguments: {} } })], state)
    expect(state.live.m1.map((s) => s.kind)).toEqual(['text', 'tool', 'tool'])
  })

  test('drafts left when the agent stops running are dropped', () => {
    // Condition: a tool call is streaming when the agent is cancelled.
    // Expected: the draft disappears; streamed text stays.
    const state = apply([
      ev('agent.created', { ...agent('m1', 'main') }, 'm1'),
      ev('llm.delta', { kind: 'content', delta: 'Hi' }, 'm1', null),
      ev('llm.tool_delta', { index: 0, id: 'c1', name: 'write', delta: '{' }, 'm1', null),
      ev('agent.status', { status: 'cancelled', hold: false }),
    ])
    expect(state.live.m1).toEqual([{ kind: 'text', content: 'Hi', reasoning: '' }])
  })

  test('main settling bumps its settle counter and a sync clears the live buffer', () => {
    // Condition: main finishes its turn (status done), then the client resyncs.
    // Expected: settle counter increments once; synced clears live + pending.
    let state = apply([
      ev('agent.created', { ...agent('m1', 'main') }, 'm1'),
      ev('llm.delta', { kind: 'content', delta: 'Hi' }, 'm1', null),
    ])
    state = sessionReducer(state, { type: 'send', text: 'hello', after: -1 })
    expect(state.pendingUser).toEqual(['hello'])
    state = apply([ev('agent.status', { status: 'running', hold: false })], state)
    expect(state.settled.m1).toBeUndefined()
    state = apply([ev('agent.status', { status: 'done', hold: false })], state)
    expect(state.settled.m1).toBe(1)
    state = sessionReducer(state, { type: 'sent' })
    state = sessionReducer(state, { type: 'synced', agentId: 'm1' })
    expect(state.live.m1).toEqual([])
    expect(state.pendingUser).toEqual([])
  })

  test('a sync while the send is in flight keeps the pending message', () => {
    // Condition: a rewind resets agent state, so a refetch syncs before the
    // server has stored the resent message; the request is still open.
    // Expected: the message stays shown until the request ends and a later sync.
    let state = sessionReducer(initialSessionState(), { type: 'main', id: 'm1' })
    state = sessionReducer(state, { type: 'send', text: 'edited', after: -1 })
    state = apply([ev('session.rewound', { seq: 0 }, null)], state)
    state = sessionReducer(state, { type: 'synced', agentId: 'm1' })
    expect(state.pendingUser).toEqual(['edited'])
    state = sessionReducer(state, { type: 'sent' })
    expect(state.pendingUser).toEqual(['edited'])
    state = sessionReducer(state, { type: 'synced', agentId: 'm1' })
    expect(state.pendingUser).toEqual([])
  })

  test('a send records the last stored message it follows', () => {
    // Condition: a message is sent after stored message 4, then a rewind to
    // message 2 is sent (it follows message 1) while the first is still pending.
    // Expected: the earliest position is kept, so stored copies of both can be found.
    let state = sessionReducer(initialSessionState(), { type: 'send', text: 'a', after: 4 })
    expect(state.pendingAfter).toBe(4)
    state = sessionReducer(state, { type: 'send', text: 'b', after: 1 })
    expect(state.pendingAfter).toBe(1)
    state = apply([ev('session.rewound', { seq: 2 }, null)], state)
    expect(state.pendingAfter).toBe(1)
  })

  test('a failed send removes its optimistic message', () => {
    let state = sessionReducer(initialSessionState(), { type: 'send', text: 'x', after: -1 })
    state = sessionReducer(state, { type: 'send-failed', text: 'x' })
    expect(state.pendingUser).toEqual([])
  })
})

describe('approvals', () => {
  test('requested approvals become pending and decisions update them', () => {
    const state = apply([
      ev('approval.requested', { id: 'a1', tool: 'bash', arguments: { command: 'ls' } }, 'e1'),
      ev('approval.requested', { id: 'a2', tool: 'write', args: { path: 'f' } }, 'e1'),
      ev('approval.decided', { id: 'a1', status: 'approved' }, 'e1'),
    ])
    expect(state.approvals.a1).toMatchObject({ status: 'approved', tool: 'bash' })
    expect(state.approvals.a2).toMatchObject({
      status: 'pending',
      agentId: 'e1',
      args: { path: 'f' },
    })
  })

  test('a pending snapshot adds rows from the approvals endpoint', () => {
    const state = sessionReducer(initialSessionState(), {
      type: 'approvals',
      approvals: [
        { id: 'a9', agent_run_id: 'e1', tool_name: 'edit', args: {}, status: 'pending', created_at: 0 },
      ],
    })
    expect(state.approvals.a9).toMatchObject({ tool: 'edit', status: 'pending' })
  })
})

describe('other events', () => {
  test('usage accumulates per agent and screen frames are tracked', () => {
    const state = apply([
      ev('llm.usage', { input_tokens: 10, output_tokens: 2, total_tokens: 12 }, 'w1'),
      ev('llm.usage', { input_tokens: 5, output_tokens: 1, total_tokens: 6 }, 'w1'),
      ev('screen.frame', { frame_id: 'f7', width: 10, height: 10 }, 'a1'),
      ev('screen.frame', { frame_id: 'f8', width: 10, height: 10 }, 'a2'),
      ev('screen.frame', { frame_id: 'f9', width: 10, height: 10 }, 'a1'),
    ])
    expect(state.usage.w1).toEqual({ input: 15, output: 3, total: 18 })
    expect(state.frames).toEqual({ a1: 'f9', a2: 'f8' })
    expect(state.frameAgent).toBe('a1')
    expect(state.frameHistory.a1.map((f) => f.id)).toEqual(['f7', 'f9'])
    expect(state.frameHistory.a2).toEqual([{ id: 'f8', at: 0, seq: expect.any(Number) }])
  })

  test('context use is the latest input token count per agent', () => {
    // Condition: two calls for w1, then a usage event without input tokens.
    // Expected: w1's context use is the latest call's input (5), not the sum,
    // and an event without a number leaves it unchanged.
    const state = apply([
      ev('llm.usage', { input_tokens: 10, output_tokens: 2 }, 'w1'),
      ev('llm.usage', { input_tokens: 5, output_tokens: 1 }, 'w1'),
      ev('llm.usage', { output_tokens: 4 }, 'w1'),
      ev('llm.usage', { input_tokens: 7 }, 'w2'),
    ])
    expect(state.contextUse).toEqual({ w1: 5, w2: 7 })
  })
})

describe('SSE dedupe', () => {
  test('ignores persisted events at or below the last seen seq', () => {
    // Condition: a reconnect replays seq 5 and 6 after 6 was applied.
    // Expected: replayed events change nothing; lastSeq stays 6.
    const first = apply([
      ev('llm.usage', { input_tokens: 1, output_tokens: 1, total_tokens: 2 }, 'w1', 5),
      ev('llm.usage', { input_tokens: 1, output_tokens: 1, total_tokens: 2 }, 'w1', 6),
    ])
    const replayed = apply(
      [
        ev('llm.usage', { input_tokens: 1, output_tokens: 1, total_tokens: 2 }, 'w1', 5),
        ev('llm.usage', { input_tokens: 1, output_tokens: 1, total_tokens: 2 }, 'w1', 6),
      ],
      first,
    )
    expect(replayed).toBe(first)
    expect(replayed.lastSeq).toBe(6)
    expect(replayed.usage.w1.total).toBe(4)
  })
})

describe('work refresh', () => {
  test('bumps workVersion on work tool calls and terminal worker statuses only', () => {
    // Condition: work tools finish, an unrelated tool finishes, a work tool only
    // starts, a worker runs then ends, and a subagent ends.
    // Expected: only finished work tools and the worker ending bump the counter.
    const work = ['set_goal', 'update_goal', 'create_tasks', 'update_task', 'execute_task', 'record_fact', 'draft_tasks']
    let state = apply([
      ev('agent.created', { ...agent('d1', 'information_digester') }, 'd1'),
      ev('agent.created', { ...agent('e1', 'task_executor', 'd1') }, 'e1'),
    ])
    expect(state.workVersion).toBe(0)
    state = apply(work.map((name) => ev('tool.finished', { call: { id: name, name }, result: 'ok' }, 'd1')), state)
    expect(state.workVersion).toBe(work.length)
    state = apply(
      [
        ev('tool.finished', { call: { id: 'r', name: 'read_file' }, result: 'x' }, 'd1'),
        ev('tool.started', { call: { id: 's', name: 'set_goal' } }, 'd1'),
        ev('agent.status', { status: 'running', hold: false }, 'd1'),
        ev('agent.status', { status: 'done', hold: false }, 'e1'),
      ],
      state,
    )
    expect(state.workVersion).toBe(work.length)
    state = apply([ev('agent.status', { status: 'failed', hold: false }, 'd1')], state)
    expect(state.workVersion).toBe(work.length + 1)
  })
})

describe('status groups', () => {
  test('counts agents per call-strip group', () => {
    // Condition: one agent per status, plus a held paused agent and an unknown status.
    // Expected: pending and unknown are not counted; paused counts held and unheld;
    // failed, cancelled and interrupted count as stopped.
    const statuses = ['awaiting_approval', 'running', 'running', 'paused', 'done', 'failed', 'cancelled', 'interrupted', 'pending', 'warming_up']
    const agents = statuses.map((status, i) => ({ ...agent(`a${i}`, 'task_executor'), status }) as AgentSummary)
    agents.push({ ...agent('h1', 'information_digester'), status: 'paused', hold: true })
    expect(statusCounts(agents)).toEqual({ need: 1, running: 2, paused: 2, done: 1, stopped: 3 })
  })
})

describe('steering messages', () => {
  test('a sent steer turns delivered on the matching run.steered event', () => {
    let state = sessionReducer(initialSessionState(), { type: 'steer-sent', agentId: 'e1', text: 'use port 80' })
    state = sessionReducer(state, { type: 'steer-sent', agentId: 'e2', text: 'stop' })
    expect(state.steers.map((s) => s.status)).toEqual(['sent', 'sent'])
    state = apply([ev('run.steered', { content: 'User says: use port 80' }, 'e1')], state)
    expect(state.steers.map((s) => s.status)).toEqual(['delivered', 'sent'])
  })
})

describe('stream gaps', () => {
  test('a reconnect marks agents with live output until their messages sync', () => {
    let state = apply([ev('llm.delta', { delta: 'hel' }, 'm1', null)])
    state = sessionReducer(state, { type: 'reconnected' })
    expect(state.gaps).toEqual({ m1: true })
    state = sessionReducer(state, { type: 'synced', agentId: 'm1' })
    expect(state.gaps).toEqual({})
  })

  test('a reconnect with nothing streaming marks nothing', () => {
    expect(sessionReducer(initialSessionState(), { type: 'reconnected' }).gaps).toEqual({})
  })
})

describe('calls', () => {
  test('records each LLM call with tokens and the speed watched live', () => {
    const at = (type: string, payload: Record<string, unknown>, t: number, seq: number | null) => ({
      ...ev(type, payload, 'a1', seq),
      created_at: t,
    })
    const state = apply([
      at('llm.usage', { input_tokens: 100, output_tokens: 20 }, 5, nextSeq++),
      at('llm.delta', { delta: 'x' }, 10, null),
      at('llm.delta', { delta: 'y' }, 10.5, null),
      at('llm.usage', { input_tokens: 150, output_tokens: 50 }, 12, nextSeq++),
    ])
    expect(state.calls.a1).toEqual([
      { input: 100, output: 20, tps: null, at: 5 },
      { input: 150, output: 50, tps: 25, at: 12 },
    ])
  })
})

describe('worker reports', () => {
  test('remembers the latest worker.finished for report-turn labels', () => {
    const state = apply([ev('worker.finished', { worker_id: 'w1', status: 'done', summary: 'ok' }, 'w1')])
    expect(state.lastReport).toEqual({ workerId: 'w1', status: 'done', summary: 'ok' })
  })
})

describe('rewind', () => {
  test('a session.rewound event forgets later agents and output but keeps the stream position', () => {
    // Condition: main and a worker streamed output; the user has a message pending.
    // Expected: agents, live output and approvals are cleared, the main id,
    // pending message and event position stay, and the rewind counter bumps.
    let state = apply([
      ev('agent.created', agent('m1', 'main') as unknown as Record<string, unknown>, 'm1'),
      ev('agent.created', agent('w1', 'information_digester', 'm1') as unknown as Record<string, unknown>, 'w1'),
      ev('llm.delta', { content: 'hello' }, 'm1'),
      ev('approval.requested', { id: 'ap1', tool: 'bash', args: {} }, 'w1'),
    ])
    state = sessionReducer(state, { type: 'main', id: 'm1' })
    state = sessionReducer(state, { type: 'send', text: 'edited', after: -1 })
    const before = state
    state = apply([ev('session.rewound', { seq: 2 }, null)], state)
    expect(state.agentOrder).toEqual([])
    expect(state.live).toEqual({})
    expect(state.approvals).toEqual({})
    expect(state.mainId).toBe('m1')
    expect(state.pendingUser).toEqual(['edited'])
    expect(state.lastSeq).toBeGreaterThan(before.lastSeq)
    expect(state.rewinds).toBe(before.rewinds + 1)
    expect(state.changesVersion).toBe(before.changesVersion + 1)
  })
})

describe('ask_user questions', () => {
  const questions = [{ question: 'Which?', multi_select: false, options: [{ label: 'A' }, { label: 'B' }] }]
  const asked = (callId: string, agentId: string) => ev('question.asked', { call_id: callId, questions }, agentId)
  const status = (agentId: string, value: string) => ev('agent.status', { status: value, hold: false }, agentId)

  function withAgent(id = 'a1') {
    return sessionReducer(initialSessionState(), { type: 'agents', agents: [{ ...agent(id, 'task_analyzer'), status: 'running' }] })
  }

  test('a pending agent with a pending question needs the user, and goes back after the answer', () => {
    // Condition: question.asked then agent.status pending; later question.answered then running.
    // Expected: shown as awaiting_approval ("needs you") with an open card; then running, no card.
    let state = apply([asked('c1', 'a1'), status('a1', 'pending')], withAgent())
    expect(state.agents.a1.status).toBe('awaiting_approval')
    expect(statusCounts(Object.values(state.agents)).need).toBe(1)
    expect(openQuestions(state).map((q) => q.call_id)).toEqual(['c1'])
    state = apply([ev('question.answered', { call_id: 'c1', status: 'answered' }, 'a1')], state)
    expect(state.agents.a1.status).toBe('pending')
    expect(openQuestions(state)).toEqual([])
    state = apply([status('a1', 'running')], state)
    expect(state.agents.a1.status).toBe('running')
  })

  test('a pending agent without a question is still not started', () => {
    // Condition: an agent row is pending (before run.started) and nothing is asked.
    // Expected: it keeps the plain pending status and needs no one.
    const state = apply([status('a1', 'pending')], withAgent())
    expect(state.agents.a1.status).toBe('pending')
    expect(statusCounts(Object.values(state.agents)).need).toBe(0)
  })

  test('a cancelled question closes its card', () => {
    const state = apply(
      [asked('c1', 'a1'), status('a1', 'pending'), ev('question.answered', { call_id: 'c1', status: 'cancelled' }, 'a1'), status('a1', 'cancelled')],
      withAgent(),
    )
    expect(openQuestions(state)).toEqual([])
    expect(state.agents.a1.status).toBe('cancelled')
  })

  test('a replayed question whose agent was interrupted by a restart shows no card', () => {
    // Condition: replay has question.asked but no answer; recovery marked the agent interrupted.
    // Expected: no open card.
    const state = apply([asked('c1', 'a1'), status('a1', 'pending'), status('a1', 'interrupted')], withAgent())
    expect(openQuestions(state)).toEqual([])
  })

  test('the questions snapshot is the source of truth for open cards', () => {
    // Condition: the agents snapshot says pending; the REST list holds one call.
    // Expected: the agent needs the user and the card is open; an empty snapshot clears it.
    let state = sessionReducer(initialSessionState(), { type: 'agents', agents: [{ ...agent('a1', 'main'), status: 'pending' }] })
    state = sessionReducer(state, {
      type: 'questions',
      questions: [{ call_id: 'c9', agent_run_id: 'a1', questions, created_at: 1 }],
    })
    expect(state.agents.a1.status).toBe('awaiting_approval')
    expect(openQuestions(state).map((q) => q.call_id)).toEqual(['c9'])
    state = sessionReducer(state, { type: 'questions', questions: [] })
    expect(state.agents.a1.status).toBe('pending')
    expect(openQuestions(state)).toEqual([])
  })
})
