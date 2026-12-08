/** Pure session store: folds SSE events and REST snapshots into UI state. */
import type { AgentStatus, AgentSummary, Approval, StreamEvent } from '../api/types'

export interface LiveText {
  kind: 'text'
  content: string
  reasoning: string
}

export interface LiveTool {
  kind: 'tool'
  id: string
  name: string
  arguments: unknown
  result?: string
}

export type LiveSegment = LiveText | LiveTool

export interface PendingApproval {
  id: string
  agentId: string | null
  tool: string
  args: unknown
  status: string
}

export interface Usage {
  input: number
  output: number
  total: number
}

export interface SessionState {
  /** Highest persisted event seq applied (SSE dedupe). */
  lastSeq: number
  agents: Record<string, AgentSummary>
  agentOrder: string[]
  mainId: string | null
  /** Main agent output streamed since the last message sync. */
  live: LiveSegment[]
  /** Optimistic user messages not yet in the persisted history. */
  pendingUser: string[]
  approvals: Record<string, PendingApproval>
  usage: Record<string, Usage>
  frameId: string | null
  /** Increments whenever the main agent's run settles (refetch its messages). */
  mainSettled: number
  /** Increments on every status change per agent (refetch its trace). */
  agentVersion: Record<string, number>
  /** Increments after each finished tool call (file changes may exist). */
  changesVersion: number
}

export type SessionAction =
  | { type: 'event'; event: StreamEvent }
  | { type: 'agents'; agents: AgentSummary[] }
  | { type: 'approvals'; approvals: Approval[] }
  | { type: 'main'; id: string }
  | { type: 'send'; text: string }
  | { type: 'send-failed'; text: string }
  | { type: 'synced' }
  | { type: 'approval-decided'; id: string; approve: boolean }

const ACTIVE: ReadonlySet<AgentStatus> = new Set(['pending', 'running', 'awaiting_approval'])

/** True when an agent is currently working (or waiting on approval). */
export function isActive(status: AgentStatus | undefined): boolean {
  return status !== undefined && ACTIVE.has(status)
}

export function initialSessionState(): SessionState {
  return {
    lastSeq: 0,
    agents: {},
    agentOrder: [],
    mainId: null,
    live: [],
    pendingUser: [],
    approvals: {},
    usage: {},
    frameId: null,
    mainSettled: 0,
    agentVersion: {},
    changesVersion: 0,
  }
}

function upsertAgent(state: SessionState, agent: AgentSummary): SessionState {
  const known = agent.id in state.agents
  const isMain = agent.role === 'main' && !agent.parent_id
  return {
    ...state,
    agents: { ...state.agents, [agent.id]: { ...state.agents[agent.id], ...agent } },
    agentOrder: known ? state.agentOrder : [...state.agentOrder, agent.id],
    mainId: isMain && !state.mainId ? agent.id : state.mainId,
  }
}

function applyStatus(state: SessionState, id: string, payload: Record<string, unknown>) {
  const current = state.agents[id]
  if (!current) return state
  const status = payload.status as AgentStatus
  const hold = typeof payload.hold === 'boolean' ? payload.hold : current.hold
  const settled = id === state.mainId && !isActive(status)
  return {
    ...state,
    agents: { ...state.agents, [id]: { ...current, status, hold } },
    agentVersion: { ...state.agentVersion, [id]: (state.agentVersion[id] ?? 0) + 1 },
    mainSettled: state.mainSettled + (settled ? 1 : 0),
  }
}

function applyDelta(state: SessionState, payload: Record<string, unknown>): SessionState {
  const delta = String(payload.delta ?? '')
  const field = payload.kind === 'reasoning' ? 'reasoning' : 'content'
  const last = state.live.at(-1)
  const base: LiveText =
    last?.kind === 'text' ? last : { kind: 'text', content: '', reasoning: '' }
  const next = { ...base, [field]: base[field] + delta }
  const head = last?.kind === 'text' ? state.live.slice(0, -1) : state.live
  return { ...state, live: [...head, next] }
}

interface CallPayload {
  id?: string
  name?: string
  arguments?: unknown
}

function applyTool(state: SessionState, payload: Record<string, unknown>, done: boolean) {
  const call = (payload.call ?? {}) as CallPayload
  const id = String(call.id ?? '')
  const found = state.live.some((s) => s.kind === 'tool' && s.id === id)
  const result = done ? String(payload.result ?? '') : undefined
  const live = found
    ? state.live.map((s) => (s.kind === 'tool' && s.id === id ? { ...s, result } : s))
    : [
        ...state.live,
        {
          kind: 'tool' as const,
          id,
          name: String(call.name ?? 'tool'),
          arguments: call.arguments,
          ...(done ? { result } : {}),
        },
      ]
  return { ...state, live }
}

function addUsage(state: SessionState, id: string, payload: Record<string, unknown>) {
  const prev = state.usage[id] ?? { input: 0, output: 0, total: 0 }
  const usage = {
    input: prev.input + Number(payload.input_tokens ?? 0),
    output: prev.output + Number(payload.output_tokens ?? 0),
    total: prev.total + Number(payload.total_tokens ?? 0),
  }
  return { ...state, usage: { ...state.usage, [id]: usage } }
}

function setApproval(state: SessionState, approval: PendingApproval): SessionState {
  return { ...state, approvals: { ...state.approvals, [approval.id]: approval } }
}

function decideApproval(state: SessionState, id: string, status: string): SessionState {
  const current = state.approvals[id]
  return current ? setApproval(state, { ...current, status }) : state
}

function applyEvent(state: SessionState, event: StreamEvent): SessionState {
  const { payload, agent_run_id: agentId } = event
  const isMain = agentId !== null && agentId === state.mainId
  switch (event.type) {
    case 'agent.created':
      return upsertAgent(state, { ...(payload as unknown as AgentSummary), id: String(payload.id ?? agentId) })
    case 'agent.status':
      return agentId ? applyStatus(state, agentId, payload) : state
    case 'llm.delta':
      return isMain ? applyDelta(state, payload) : state
    case 'tool.started':
      return isMain ? applyTool(state, payload, false) : state
    case 'tool.finished': {
      const next = isMain ? applyTool(state, payload, true) : state
      return { ...next, changesVersion: next.changesVersion + 1 }
    }
    case 'llm.usage':
      return agentId ? addUsage(state, agentId, payload) : state
    case 'approval.requested':
      return setApproval(state, {
        id: String(payload.id),
        agentId,
        tool: String(payload.tool ?? 'tool'),
        args: payload.args ?? payload.arguments ?? {},
        status: 'pending',
      })
    case 'approval.decided':
      return decideApproval(state, String(payload.id), String(payload.status))
    case 'screen.frame':
      return { ...state, frameId: String(payload.frame_id) }
    default:
      return state
  }
}

export function sessionReducer(state: SessionState, action: SessionAction): SessionState {
  switch (action.type) {
    case 'event': {
      const { seq } = action.event
      if (seq !== null && seq <= state.lastSeq) return state
      const next = applyEvent(state, action.event)
      return seq === null ? next : { ...next, lastSeq: seq }
    }
    case 'agents':
      return action.agents.reduce(upsertAgent, state)
    case 'approvals':
      return action.approvals.reduce(
        (s, a) =>
          setApproval(s, { id: a.id, agentId: a.agent_run_id, tool: a.tool_name, args: a.args, status: a.status }),
        state,
      )
    case 'main':
      return { ...state, mainId: action.id }
    case 'send':
      return { ...state, pendingUser: [...state.pendingUser, action.text] }
    case 'send-failed': {
      const index = state.pendingUser.lastIndexOf(action.text)
      return { ...state, pendingUser: state.pendingUser.filter((_, i) => i !== index) }
    }
    case 'synced':
      return { ...state, live: [], pendingUser: [] }
    case 'approval-decided':
      return decideApproval(state, action.id, action.approve ? 'approved' : 'denied')
  }
}

/** Where an agent's file writes land: its private sandbox copy or the workdir. */
export function agentLocation(agent: AgentSummary, workdir: string): { label: string; path: string } {
  return agent.sandbox_dir ? { label: 'sandbox', path: agent.sandbox_dir } : { label: 'workdir', path: workdir }
}

export interface AgentNode {
  agent: AgentSummary
  children: AgentNode[]
}

/** Nest agents by `parent_id`; agents with unknown parents become roots. */
export function agentTree(agents: AgentSummary[]): AgentNode[] {
  const nodes = new Map(agents.map((a) => [a.id, { agent: a, children: [] as AgentNode[] }]))
  const roots: AgentNode[] = []
  for (const node of nodes.values()) {
    const parent = node.agent.parent_id ? nodes.get(node.agent.parent_id) : undefined
    ;(parent ? parent.children : roots).push(node)
  }
  return roots
}
