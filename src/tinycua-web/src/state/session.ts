/** Pure session store: folds SSE events and REST snapshots into UI state. */
import type { AgentStatus, AgentSummary, Approval, AskedQuestion, PendingQuestion, StreamEvent } from '../api/types'
import type { WorkerReport } from './chat'
import { callTps } from './speed'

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

/** A tool call whose arguments are still streaming (no `tool.started` yet). */
export interface LiveToolDraft {
  kind: 'draft'
  /** Position of the call within its LLM response. */
  index: number
  /** Call id the later `tool.started` carries, when the provider sent one. */
  id: string | null
  name: string
  /** Argument text received so far. */
  args: string
}

export type LiveSegment = LiveText | LiveTool | LiveToolDraft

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

/** A message the user sent to one agent through `resume` (FR-051). */
export interface Steer {
  id: number
  agentId: string
  text: string
  status: 'sent' | 'delivered'
}

/** One LLM call seen on the stream (replayed or live). */
export interface CallRecord {
  input: number
  output: number
  /** Output tokens per second; null when the call was not watched live. */
  tps: number | null
  /** Event time of the call's usage report (seconds). */
  at: number
}

/** One captured frame seen on the stream. */
export interface FrameRef {
  id: string
  /** Capture time, epoch seconds. */
  at: number
  seq: number
}

export interface SessionState {
  /** Highest persisted event seq applied (SSE dedupe). */
  lastSeq: number
  /** Time (seconds) of that event. */
  lastAt: number
  agents: Record<string, AgentSummary>
  agentOrder: string[]
  mainId: string | null
  /** Per-agent output streamed since that agent's last message sync. */
  live: Record<string, LiveSegment[]>
  /** Optimistic user messages not yet in the persisted history. */
  pendingUser: string[]
  /** Seq of the last stored main message when the oldest of `pendingUser` was sent; -1 for none. */
  pendingAfter: number
  /**
   * Send or rewind requests still open. The server holds each one for the whole turn, so
   * while any is open a sync may predate the stored message and must keep `pendingUser`.
   */
  sending: number
  approvals: Record<string, PendingApproval>
  /** Pending `ask_user` calls by tool call id (see `openQuestions`). */
  questions: Record<string, PendingQuestion>
  usage: Record<string, Usage>
  /** Latest call's input tokens per agent: its current context size. */
  contextUse: Record<string, number>
  /** Latest screen frame id per agent (each agent has its own display). */
  frames: Record<string, string>
  /** Agent whose screen produced the newest frame. */
  frameAgent: string | null
  /** Every frame per agent, oldest first (filmstrip fallback, FR-011). */
  frameHistory: Record<string, FrameRef[]>
  /** Per-agent counter, bumped whenever its run settles (refetch its messages). */
  settled: Record<string, number>
  /** Increments on every status change per agent (refetch its trace). */
  agentVersion: Record<string, number>
  /** Increments after each finished tool call (file changes may exist). */
  changesVersion: number
  /** Increments when a worker's goal, tasks or facts may have changed. */
  workVersion: number
  steers: Steer[]
  /** Agents whose live output may have missed text across a stream reconnect. */
  gaps: Record<string, true>
  /** Every LLM call per agent, in order. */
  calls: Record<string, CallRecord[]>
  /** Time of the first streamed delta of each agent's current call. */
  callStart: Record<string, number>
  /** Latest `worker.finished` report seen. */
  lastReport: WorkerReport | null
  /** Increments when the session is rewound (refetch agents, approvals and history). */
  rewinds: number
}

export type SessionAction =
  | { type: 'event'; event: StreamEvent }
  | { type: 'agents'; agents: AgentSummary[] }
  | { type: 'approvals'; approvals: Approval[] }
  /** The session's pending `ask_user` calls from the API: the source of truth. */
  | { type: 'questions'; questions: PendingQuestion[] }
  | { type: 'question-answered'; callId: string }
  | { type: 'main'; id: string }
  | { type: 'send'; text: string; after: number }
  | { type: 'send-failed'; text: string }
  /** A send or rewind request ended; its message is in the history now. */
  | { type: 'sent' }
  | { type: 'synced'; agentId: string }
  | { type: 'approval-decided'; id: string; approve: boolean }
  | { type: 'steer-sent'; agentId: string; text: string }
  | { type: 'reconnected' }

/** Tools whose finish can change a worker's goal, tasks or facts. */
const WORK_TOOLS: ReadonlySet<string> = new Set([
  'set_goal',
  'update_goal',
  'create_tasks',
  'update_task',
  'execute_task',
  'record_fact',
  'draft_tasks',
])
const TERMINAL: ReadonlySet<AgentStatus> = new Set(['done', 'failed', 'cancelled'])

const ACTIVE: ReadonlySet<AgentStatus> = new Set(['pending', 'running', 'awaiting_approval'])

/** True when an agent is currently working (or waiting on approval). */
export function isActive(status: AgentStatus | undefined): boolean {
  return status !== undefined && ACTIVE.has(status)
}

export function initialSessionState(): SessionState {
  return {
    lastSeq: 0,
    lastAt: 0,
    agents: {},
    agentOrder: [],
    mainId: null,
    live: {},
    pendingUser: [],
    pendingAfter: -1,
    sending: 0,
    approvals: {},
    questions: {},
    usage: {},
    contextUse: {},
    frames: {},
    frameAgent: null,
    frameHistory: {},
    settled: {},
    agentVersion: {},
    changesVersion: 0,
    workVersion: 0,
    steers: [],
    gaps: {},
    calls: {},
    callStart: {},
    lastReport: null,
    rewinds: 0,
  }
}

function markStart(state: SessionState, id: string, at: number): SessionState {
  return id in state.callStart ? state : { ...state, callStart: { ...state.callStart, [id]: at } }
}

function recordCall(state: SessionState, id: string, payload: Record<string, unknown>, at: number): SessionState {
  const output = Number(payload.output_tokens ?? 0)
  const call: CallRecord = {
    input: Number(payload.input_tokens ?? 0),
    output,
    tps: callTps(state.callStart[id] ?? null, at, output),
    at,
  }
  const { [id]: _done, ...callStart } = state.callStart
  return { ...state, callStart, calls: { ...state.calls, [id]: [...(state.calls[id] ?? []), call] } }
}

function deliverSteer(state: SessionState, agentId: string | null, payload: Record<string, unknown>): SessionState {
  const content = String(payload.content ?? '')
  const index = state.steers.findIndex((s) => s.agentId === agentId && s.status === 'sent' && content.includes(s.text))
  if (index < 0) return state
  return { ...state, steers: state.steers.with(index, { ...state.steers[index], status: 'delivered' }) }
}

function asking(state: SessionState, agentId: string): boolean {
  return Object.values(state.questions).some((q) => q.agent_run_id === agentId)
}

/**
 * Status to show for an agent. A waiting agent keeps the existing `pending` status; one
 * with a pending `ask_user` call needs the user, so it is shown like an approval wait.
 */
function shown(state: SessionState, agentId: string, status: AgentStatus): AgentStatus {
  return status === 'pending' && asking(state, agentId) ? 'awaiting_approval' : status
}

/** Re-derive an agent's shown status after its pending questions changed. */
function reshow(state: SessionState, agentId: string): SessionState {
  const current = state.agents[agentId]
  if (!current) return state
  const waiting = asking(state, agentId)
  let status = current.status
  if (current.status === 'pending' && waiting) status = 'awaiting_approval'
  else if (current.status === 'awaiting_approval' && !waiting && !hasPendingApproval(state, agentId)) status = 'pending'
  return status === current.status ? state : { ...state, agents: { ...state.agents, [agentId]: { ...current, status } } }
}

function hasPendingApproval(state: SessionState, agentId: string): boolean {
  return Object.values(state.approvals).some((a) => a.agentId === agentId && a.status === 'pending')
}

function setQuestion(state: SessionState, question: PendingQuestion): SessionState {
  return reshow({ ...state, questions: { ...state.questions, [question.call_id]: question } }, question.agent_run_id)
}

function dropQuestion(state: SessionState, callId: string): SessionState {
  const current = state.questions[callId]
  if (!current) return state
  const { [callId]: _gone, ...questions } = state.questions
  return reshow({ ...state, questions }, current.agent_run_id)
}

/** Pending `ask_user` calls whose agent still waits on them, oldest first. */
export function openQuestions(state: SessionState): PendingQuestion[] {
  return Object.values(state.questions)
    .filter((q) => state.agents[q.agent_run_id]?.status === 'awaiting_approval')
    .sort((a, b) => a.created_at - b.created_at)
}

function upsertAgent(state: SessionState, agent: AgentSummary): SessionState {
  const known = agent.id in state.agents
  const isMain = agent.role === 'main' && !agent.parent_id
  const merged = { ...state.agents[agent.id], ...agent }
  if (agent.status) merged.status = shown(state, agent.id, agent.status)
  return {
    ...state,
    agents: { ...state.agents, [agent.id]: merged },
    agentOrder: known ? state.agentOrder : [...state.agentOrder, agent.id],
    mainId: isMain && !state.mainId ? agent.id : state.mainId,
  }
}

function applyStatus(state: SessionState, id: string, payload: Record<string, unknown>) {
  const current = state.agents[id]
  if (!current) return state
  const status = shown(state, id, payload.status as AgentStatus)
  const hold = typeof payload.hold === 'boolean' ? payload.hold : current.hold
  const settled = isActive(status) ? state.settled : { ...state.settled, [id]: (state.settled[id] ?? 0) + 1 }
  const workerEnded = current.role === 'information_digester' && TERMINAL.has(status)
  const live = state.live[id]
  const drafts = !isActive(status) && live?.some((s) => s.kind === 'draft')
  return {
    ...state,
    live: drafts ? { ...state.live, [id]: live.filter((s) => s.kind !== 'draft') } : state.live,
    workVersion: state.workVersion + (workerEnded ? 1 : 0),
    agents: { ...state.agents, [id]: { ...current, status, hold } },
    agentVersion: { ...state.agentVersion, [id]: (state.agentVersion[id] ?? 0) + 1 },
    settled,
  }
}

function setLive(state: SessionState, id: string, segments: LiveSegment[]): SessionState {
  return { ...state, live: { ...state.live, [id]: segments } }
}

function applyDelta(state: SessionState, id: string, payload: Record<string, unknown>): SessionState {
  const delta = String(payload.delta ?? '')
  const field = payload.kind === 'reasoning' ? 'reasoning' : 'content'
  const segments = state.live[id] ?? []
  const last = segments.at(-1)
  const base: LiveText =
    last?.kind === 'text' ? last : { kind: 'text', content: '', reasoning: '' }
  const next = { ...base, [field]: base[field] + delta }
  const head = last?.kind === 'text' ? segments.slice(0, -1) : segments
  return setLive(state, id, [...head, next])
}

function applyToolDelta(state: SessionState, id: string, payload: Record<string, unknown>): SessionState {
  const index = Number(payload.index ?? 0)
  const delta = String(payload.delta ?? '')
  const segments = state.live[id] ?? []
  const at = segments.findIndex((s) => s.kind === 'draft' && s.index === index)
  if (at < 0) {
    const callId = typeof payload.id === 'string' && payload.id ? payload.id : null
    const draft: LiveToolDraft = { kind: 'draft', index, id: callId, name: String(payload.name ?? 'tool'), args: delta }
    return setLive(state, id, [...segments, draft])
  }
  const draft = segments[at] as LiveToolDraft
  return setLive(state, id, segments.with(at, { ...draft, args: draft.args + delta }))
}

/** Position of the draft a started call replaces: same call id, else the first draft. */
function draftFor(segments: LiveSegment[], callId: string): number {
  const byId = segments.findIndex((s) => s.kind === 'draft' && s.id === callId)
  return byId >= 0 ? byId : segments.findIndex((s) => s.kind === 'draft')
}

interface CallPayload {
  id?: string
  name?: string
  arguments?: unknown
}

function applyTool(state: SessionState, agentId: string, payload: Record<string, unknown>, done: boolean) {
  const call = (payload.call ?? {}) as CallPayload
  const id = String(call.id ?? '')
  const segments = state.live[agentId] ?? []
  const found = segments.some((s) => s.kind === 'tool' && s.id === id)
  const result = done ? String(payload.result ?? '') : undefined
  if (found) {
    return setLive(state, agentId, segments.map((s) => (s.kind === 'tool' && s.id === id ? { ...s, result } : s)))
  }
  const tool: LiveTool = {
    kind: 'tool',
    id,
    name: String(call.name ?? 'tool'),
    arguments: call.arguments,
    ...(done ? { result } : {}),
  }
  const draft = done ? -1 : draftFor(segments, id)
  return setLive(state, agentId, draft < 0 ? [...segments, tool] : segments.with(draft, tool))
}

function addUsage(state: SessionState, id: string, payload: Record<string, unknown>) {
  const prev = state.usage[id] ?? { input: 0, output: 0, total: 0 }
  const usage = {
    input: prev.input + Number(payload.input_tokens ?? 0),
    output: prev.output + Number(payload.output_tokens ?? 0),
    total: prev.total + Number(payload.total_tokens ?? 0),
  }
  const input = payload.input_tokens
  const contextUse = typeof input === 'number' && Number.isFinite(input) ? { ...state.contextUse, [id]: input } : state.contextUse
  return { ...state, usage: { ...state.usage, [id]: usage }, contextUse }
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
  switch (event.type) {
    case 'agent.created':
      return upsertAgent(state, { ...(payload as unknown as AgentSummary), id: String(payload.id ?? agentId) })
    case 'agent.status':
      return agentId ? applyStatus(state, agentId, payload) : state
    case 'llm.delta':
      return agentId ? applyDelta(markStart(state, agentId, event.created_at), agentId, payload) : state
    case 'llm.tool_delta':
      return agentId ? applyToolDelta(markStart(state, agentId, event.created_at), agentId, payload) : state
    case 'run.steered':
      return deliverSteer(state, agentId, payload)
    case 'worker.finished':
      return {
        ...state,
        lastReport: {
          workerId: String(payload.worker_id ?? agentId ?? ''),
          status: String(payload.status ?? ''),
          summary: String(payload.summary ?? ''),
        },
      }
    case 'tool.started':
      return agentId ? applyTool(state, agentId, payload, false) : state
    case 'tool.finished': {
      const next = agentId ? applyTool(state, agentId, payload, true) : state
      const name = String((payload.call as CallPayload | undefined)?.name ?? '')
      const work = WORK_TOOLS.has(name) ? 1 : 0
      return { ...next, changesVersion: next.changesVersion + 1, workVersion: next.workVersion + work }
    }
    case 'llm.usage':
      return agentId ? recordCall(addUsage(state, agentId, payload), agentId, payload, event.created_at) : state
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
    case 'question.asked':
      return agentId
        ? setQuestion(state, {
            call_id: String(payload.call_id),
            agent_run_id: agentId,
            questions: (payload.questions as AskedQuestion[] | undefined) ?? [],
            created_at: event.created_at,
          })
        : state
    case 'question.answered':
      return dropQuestion(state, String(payload.call_id))
    case 'session.rewound':
      // Later agents, output and approvals are gone: start over from REST snapshots.
      return {
        ...initialSessionState(),
        lastSeq: state.lastSeq,
        lastAt: state.lastAt,
        mainId: state.mainId,
        pendingUser: state.pendingUser,
        pendingAfter: state.pendingAfter,
        sending: state.sending,
        changesVersion: state.changesVersion + 1,
        workVersion: state.workVersion + 1,
        rewinds: state.rewinds + 1,
      }
    case 'screen.frame':
      if (!agentId) return state
      return {
        ...state,
        frames: { ...state.frames, [agentId]: String(payload.frame_id) },
        frameAgent: agentId,
        frameHistory: {
          ...state.frameHistory,
          [agentId]: [...(state.frameHistory[agentId] ?? []), { id: String(payload.frame_id), at: event.created_at, seq: event.seq ?? 0 }],
        },
      }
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
      return seq === null ? next : { ...next, lastSeq: seq, lastAt: action.event.created_at }
    }
    case 'agents':
      return action.agents.reduce(upsertAgent, state)
    case 'approvals':
      return action.approvals.reduce(
        (s, a) =>
          setApproval(s, { id: a.id, agentId: a.agent_run_id, tool: a.tool_name, args: a.args, status: a.status }),
        state,
      )
    case 'questions':
      return action.questions.reduce(setQuestion, Object.keys(state.questions).reduce(dropQuestion, state))
    case 'question-answered':
      return dropQuestion(state, action.callId)
    case 'main':
      return { ...state, mainId: action.id }
    case 'send':
      return {
        ...state,
        pendingUser: [...state.pendingUser, action.text],
        pendingAfter: state.pendingUser.length ? Math.min(state.pendingAfter, action.after) : action.after,
        sending: state.sending + 1,
      }
    case 'sent':
      return { ...state, sending: Math.max(0, state.sending - 1) }
    case 'send-failed': {
      const index = state.pendingUser.lastIndexOf(action.text)
      return { ...state, pendingUser: state.pendingUser.filter((_, i) => i !== index), sending: Math.max(0, state.sending - 1) }
    }
    case 'synced': {
      const { [action.agentId]: _gap, ...gaps } = state.gaps
      const next = { ...setLive(state, action.agentId, []), gaps }
      return action.agentId === state.mainId && state.sending === 0 ? { ...next, pendingUser: [] } : next
    }
    case 'steer-sent': {
      const id = (state.steers.at(-1)?.id ?? 0) + 1
      return { ...state, steers: [...state.steers, { id, agentId: action.agentId, text: action.text, status: 'sent' }] }
    }
    case 'reconnected': {
      const streaming = Object.entries(state.live).filter(([, segments]) => segments.length > 0)
      if (streaming.length === 0) return state
      return { ...state, gaps: { ...state.gaps, ...Object.fromEntries(streaming.map(([id]) => [id, true as const])) } }
    }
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

/** Call-strip status group of an agent; pending and unknown statuses have none. */
export type StatusGroup = 'need' | 'running' | 'paused' | 'done' | 'stopped'

const GROUP_OF: Record<string, StatusGroup> = {
  awaiting_approval: 'need',
  running: 'running',
  paused: 'paused',
  done: 'done',
  failed: 'stopped',
  cancelled: 'stopped',
  interrupted: 'stopped',
}

export function statusGroup(agent: AgentSummary): StatusGroup | null {
  return GROUP_OF[agent.status] ?? null
}

/** Number of agents in each call-strip status group. */
export function statusCounts(agents: AgentSummary[]): Record<StatusGroup, number> {
  const counts: Record<StatusGroup, number> = { need: 0, running: 0, paused: 0, done: 0, stopped: 0 }
  for (const agent of agents) {
    const group = statusGroup(agent)
    if (group) counts[group] += 1
  }
  return counts
}
