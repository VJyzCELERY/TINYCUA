/** Typed client for the TinyCUA HTTP API (same origin, `/api`). */
import type {
  AgentSummary,
  Approval,
  PendingQuestion,
  QuestionAnswer,
  Attachment,
  FrameEntry,
  ProfileTestResult,
  FileChange,
  FolderEntry,
  FolderListing,
  ModelProfile,
  ModelProfileInput,
  SendResult,
  Session,
  SessionInput,
  ServerInfo,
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

/**
 * True when an error means the route itself is missing (an older server), as opposed to
 * a contract error from an existing route: the contract always sends `{error: {code}}`.
 */
export function isMissingRoute(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false
  return error.status === 405 || error.code === 'bad_response' || (error.status === 404 && error.code === 'http_error')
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
  try {
    return (await response.json()) as T
  } catch {
    // An older server answers unknown GET routes with the app page.
    throw new ApiError(response.status, 'bad_response', 'Unexpected response from the server')
  }
}

const enc = encodeURIComponent
const session = (id: string) => `/api/sessions/${enc(id)}`

export const api = {
  serverInfo: () => request<ServerInfo>('GET', '/api/server'),
  getSettings: () => request<Settings>('GET', '/api/settings'),
  putSettings: (patch: Partial<Settings>) => request<Settings>('PUT', '/api/settings', patch),
  listFolders: (path?: string) =>
    request<FolderListing>('GET', path ? `/api/folders?path=${encodeURIComponent(path)}` : '/api/folders'),
  /** Make the folder `name` directly inside the existing absolute folder `parent`. */
  createFolder: (parent: string, name: string) => request<FolderEntry>('POST', '/api/folders', { parent, name }),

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
  rewind: (id: string, seq: number, text: string) =>
    request<SendResult & { restored: string[] }>('POST', `${session(id)}/rewind`, { seq, text }),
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
  pendingQuestions: (id: string) => request<PendingQuestion[]>('GET', `${session(id)}/questions`),
  answerQuestion: (callId: string, answers: QuestionAnswer[]) =>
    request<{ call_id: string; status: string }>('POST', `/api/questions/${enc(callId)}/answer`, { answers }),
  deleteSession: (id: string) => request<void>('DELETE', session(id)),

  /** Backend addition (BE-FR-004); `isMissingRoute` on an older server. */
  sessionFrames: async (id: string) => {
    const rows = await request<unknown>('GET', `${session(id)}/frames`)
    // An older server answers unknown GETs with the app page, not JSON.
    if (!Array.isArray(rows)) throw new ApiError(404, 'http_error', 'Frame list not available')
    return rows as FrameEntry[]
  },
  /**
   * Whether the server can test profiles (BE-FR-030): asks to test a profile that
   * cannot exist, which an existing route refuses as not found without running anything.
   */
  profileTestSupported: async () => {
    try {
      await request<unknown>('POST', '/api/model-profiles/__probe__/test')
      return true
    } catch (e) {
      return !isMissingRoute(e) && !(e instanceof ApiError && e.status === 0)
    }
  },
  /** Backend addition (BE-FR-030). */
  testProfile: (id: string) => request<ProfileTestResult>('POST', `/api/model-profiles/${enc(id)}/test`),
  /**
   * Whether the server stores attachments (BE-FR-014). Probes the delete route with an
   * empty path: an existing route refuses it as invalid input and removes nothing.
   */
  attachmentsSupported: async (id: string) => {
    try {
      await request<void>('DELETE', `${session(id)}/attachments?path=`)
      return true
    } catch (e) {
      return !isMissingRoute(e) && !(e instanceof ApiError && e.status === 0)
    }
  },
  deleteAttachment: (id: string, path: string) =>
    request<void>('DELETE', `${session(id)}/attachments?path=${enc(path)}`),
  /** Upload one file with progress; resolves with the stored attachment. */
  uploadAttachment: (id: string, file: File, onProgress: (fraction: number) => void, signal: AbortSignal) =>
    new Promise<Attachment>((resolve, reject) => {
      const xhr = new XMLHttpRequest()
      xhr.open('PUT', `${session(id)}/attachments?name=${enc(file.name)}`)
      if (file.type) xhr.setRequestHeader('Content-Type', file.type)
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
      xhr.onload = () => {
        let body: { error?: { code?: string; message?: string } } & Partial<Attachment> = {}
        try {
          body = JSON.parse(xhr.responseText)
        } catch {
          // Non-JSON body: handled below.
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body as Attachment)
        else
          reject(
            new ApiError(
              xhr.status,
              body.error?.code ?? 'http_error',
              body.error?.message ?? `Upload failed (HTTP ${xhr.status})`,
            ),
          )
      }
      xhr.onerror = () => reject(new ApiError(0, 'network', 'Cannot reach the TinyCUA server'))
      xhr.onabort = () => reject(new ApiError(0, 'aborted', 'Upload cancelled'))
      signal.addEventListener('abort', () => xhr.abort())
      xhr.send(file)
    }),
}

/** URLs used directly by the browser (downloads, images, SSE). */
export const urls = {
  events: (id: string) => `${session(id)}/events`,
  export: (id: string, format: 'json' | 'jsonl') => `${session(id)}/export?format=${format}`,
  screen: (id: string) => `${session(id)}/screen.png`,
  frame: (frameId: string) => `/api/frames/${enc(frameId)}.png`,
}
