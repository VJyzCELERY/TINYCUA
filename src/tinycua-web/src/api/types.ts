/** Wire types from the TinyCUA HTTP API contract. */

export type ApprovalMode = 'ask' | 'yolo'

export type AgentStatus =
  | 'pending'
  | 'running'
  | 'paused'
  | 'awaiting_approval'
  | 'done'
  | 'failed'
  | 'cancelled'
  | 'interrupted'

export interface Settings {
  max_parallel_llm: number
  searxng_url: string | null
  allow_private_fetch: boolean
  retention_days: number
  retention_max_gb: number
  /** LLM turns per agent run; 0 = no limit. */
  max_iterations: number
  /** Review fix rounds per task; 0 = no limit. */
  max_fix_rounds: number
}

export interface ModelProfile {
  id: string
  name: string
  base_url: string
  model: string
  supports_vision: boolean
  max_context: number
  created_at: string | number
  has_api_key: boolean
}

export interface ModelProfileInput {
  name: string
  base_url: string
  model: string
  api_key?: string
  supports_vision?: boolean
  max_context?: number
}

export interface Session {
  id: string
  title: string
  workdir: string
  model_profile_id: string | null
  approval_mode: ApprovalMode
  created_at: string | number
  updated_at: string | number
}

export interface SessionInput {
  title?: string
  workdir?: string
  model_profile_id?: string | null
  approval_mode?: ApprovalMode
}

export interface AgentSummary {
  id: string
  parent_id: string | null
  worker_id: string | null
  role: string
  status: AgentStatus
  hold: boolean
  title: string | null
  result: string | null
  error: string | null
  created_at: string | number
  ended_at: string | number | null
  /** Where a sandboxed agent's writes go; null = it writes the session workdir. */
  sandbox_dir: string | null
  /** Task whose execute_task delegation chain the agent belongs to. */
  task_id?: number | null
}

export interface ToolCall {
  id: string
  type?: string
  function: { name: string; arguments: string }
}

export interface ContentPart {
  type: string
  text?: string
  [key: string]: unknown
}

export interface TraceMessage {
  seq: number
  role: 'system' | 'user' | 'assistant' | 'tool' | 'tool_result'
  content: string | ContentPart[] | null
  tool_calls?: ToolCall[] | null
  tool_call_id?: string | null
  /** Call id on stored ``tool_result`` rows (the runtime's message shape). */
  call_id?: string | null
  reasoning_content?: string | null
  [key: string]: unknown
}

export interface StreamEvent {
  seq: number | null
  session_id: string
  agent_run_id: string | null
  type: string
  payload: Record<string, unknown>
  created_at: number
}

export interface FileChange {
  id: string
  agent_run_id: string | null
  path: string
  diff: string
  created_at: string | number
  reverted_at: string | number | null
}

export interface Approval {
  id: string
  agent_run_id: string | null
  tool_name: string
  args: Record<string, unknown>
  status: string
  created_at: string | number
}

export interface SendResult {
  reply: string | null
  main_id: string
}

export type TaskStatus = 'pending' | 'in_progress' | 'done' | 'failed' | 'skipped'

export interface WorkTask {
  id: number
  parent_id: number | null
  title: string
  description: string
  status: TaskStatus
  result: string
}

export interface WorkFact {
  id: number
  agent_run_id: string | null
  statement: string
  source: string
  created_at: number
}

/** One worker's goal, task list and facts (`GET /api/sessions/{id}/work`). */
export interface WorkerWork {
  worker_id: string
  title: string
  status: AgentStatus
  goal: string | null
  goal_version: number | null
  /** One or two sentences; task-focused agents see this instead of the full goal. */
  goal_summary: string | null
  tasks: WorkTask[]
  facts: WorkFact[]
}
