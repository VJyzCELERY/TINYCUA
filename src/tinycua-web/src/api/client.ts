/** Typed client for the TinyCUA HTTP API (same origin, `/api`). */
import type {
  AgentSummary,
  Approval,
  FileChange,
  ModelProfile,
  ModelProfileInput,
  SendResult,
  Session,
  SessionInput,
  Settings,
  TraceMessage,
  WorkerWork,
} from './types'

/** An API failure carrying the contract's `{error: {code, message}}` fields. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/** Return a user-safe message for any thrown value. */
export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Unexpected error'
}

async function toApiError(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as { error?: { code?: unknown; message?: unknown } }
    const { code, message } = body.error ?? {}
    if (typeof message === 'string') {
      return new ApiError(response.status, typeof code === 'string' ? code : 'error', message)
    }
  } catch {
    // Non-JSON body: fall through to the generic message.
  }
  return new ApiError(response.status, 'http_error', `Request failed (HTTP ${response.status})`)
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method }
  if (body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' }
    init.body = JSON.stringify(body)
  }
  let response: Response
  try {
    response = await fetch(path, init)
  } catch {
    throw new ApiError(0, 'network', 'Cannot reach the TinyCUA server')
  }
  if (!response.ok) throw await toApiError(response)
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

const enc = encodeURIComponent
const session = (id: string) => `/api/sessions/${enc(id)}`

export const api = {
  getSettings: () => request<Settings>('GET', '/api/settings'),
  putSettings: (patch: Partial<Settings>) => request<Settings>('PUT', '/api/settings', patch),

  listProfiles: () => request<ModelProfile[]>('GET', '/api/model-profiles'),
  createProfile: (input: ModelProfileInput) =>
    request<ModelProfile>('POST', '/api/model-profiles', input),
  updateProfile: (id: string, input: ModelProfileInput) =>
    request<ModelProfile>('PUT', `/api/model-profiles/${enc(id)}`, input),
  deleteProfile: (id: string) => request<void>('DELETE', `/api/model-profiles/${enc(id)}`),
  profileModels: (id: string) =>
    request<{ models: string[] }>('GET', `/api/model-profiles/${enc(id)}/models`),

  listSessions: () => request<Session[]>('GET', '/api/sessions'),
  createSession: (input: SessionInput) => request<Session>('POST', '/api/sessions', input),
  updateSession: (id: string, patch: SessionInput) =>
    request<Session>('PATCH', session(id), patch),

  sendMessage: (id: string, text: string) =>
    request<SendResult>('POST', `${session(id)}/messages`, { text }),
  interrupt: (id: string) => request<{ stopped: boolean }>('POST', `${session(id)}/interrupt`),
  listAgents: (id: string) => request<AgentSummary[]>('GET', `${session(id)}/agents`),
  controlAgent: (id: string, action: 'pause' | 'resume' | 'cancel', message?: string) =>
    request<AgentSummary>('POST', `/api/agents/${enc(id)}/control`, message ? { action, message } : { action }),
  agentMessages: (id: string) => request<TraceMessage[]>('GET', `/api/agents/${enc(id)}/messages`),

  sessionWork: (id: string) => request<WorkerWork[]>('GET', `${session(id)}/work`),
  listChanges: (id: string) => request<FileChange[]>('GET', `${session(id)}/changes`),
  revertChange: (id: string) => request<FileChange>('POST', `/api/changes/${enc(id)}/revert`),
  pendingApprovals: (id: string) =>
    request<Approval[]>('GET', `${session(id)}/approvals?status=pending`),
  decideApproval: (id: string, approve: boolean) =>
    request<Approval>('POST', `/api/approvals/${enc(id)}/decide`, { approve }),
}

/** URLs used directly by the browser (downloads, images, SSE). */
export const urls = {
  events: (id: string) => `${session(id)}/events`,
  export: (id: string, format: 'json' | 'jsonl') => `${session(id)}/export?format=${format}`,
  screen: (id: string) => `${session(id)}/screen.png`,
  frame: (frameId: string) => `/api/frames/${enc(frameId)}.png`,
}
