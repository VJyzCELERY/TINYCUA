import { useWork } from '../../hooks/useWork'
import type { AgentSummary, WorkFact, WorkerWork } from '../../api/types'
import type { SessionState } from '../../state/session'
import { taskTree, type TaskNode } from '../../state/work'
import { AgentChip } from '../AgentRef'
import { GoalRevisions } from '../GoalRevisions'
import { StatusMark } from '../StatusMark'

interface Props {
  sessionId: string
  state: SessionState
  selectedId: string | null
  /** Show a worker's trace. */
  onSelect: (id: string) => void
}

/** Agents under `workerId` whose delegation chain belongs to each task (FR-063). */
function taskAgents(state: SessionState, workerId: string): Map<number, string[]> {
  const under = (id: string) => {
    for (let a: AgentSummary | undefined = state.agents[id]; a; a = a.parent_id ? state.agents[a.parent_id] : undefined) {
      if (a.parent_id === workerId || a.worker_id === workerId) return true
    }
    return false
  }
  const byTask = new Map<number, string[]>()
  for (const id of state.agentOrder) {
    const a = state.agents[id]
    if (a?.task_id == null || !under(id)) continue
    byTask.set(a.task_id, [...(byTask.get(a.task_id) ?? []), id])
  }
  return byTask
}

function TaskItem({ node, top = false, agents }: { node: TaskNode; top?: boolean; agents: Map<number, string[]> }) {
  const { task } = node
  const workers = agents.get(task.id) ?? []
  const card = top ? 'rounded-md border border-rule px-2 py-1.5' : ''
  return (
    <li className={card}>
      <div className="py-1">
        <div className="flex items-start gap-2">
          <span className="min-w-0 flex-1">
            <span className="mr-1 font-mono text-xs text-muted">#{task.id}</span>
            <span className="font-medium">{task.title}</span>
            {task.description && <span className="block font-script text-xs text-ink">{task.description}</span>}
            {workers.length > 0 && (
              <span className="mt-0.5 flex flex-wrap gap-1">
                {workers.map((id) => (
                  <AgentChip key={id} id={id} />
                ))}
              </span>
            )}
          </span>
          <StatusMark status={task.status} />
        </div>
        {task.result && (
          <details className="group text-xs text-muted">
            <summary className="cursor-pointer truncate group-open:whitespace-pre-wrap">{task.result}</summary>
          </details>
        )}
      </div>
      {node.children.length > 0 && (
        <ul className="ml-3 border-l border-rule pl-2">
          {node.children.map((child) => (
            <TaskItem key={child.task.id} node={child} agents={agents} />
          ))}
        </ul>
      )}
    </li>
  )
}


/** Per-worker goal, task tree and facts; refetched while work changes. */
export function TasksPanel({ sessionId, state, selectedId, onSelect }: Props) {
  const { work, error } = useWork(sessionId, state.workVersion)

  function renderWorker(worker: WorkerWork) {
    const tree = taskTree(worker.tasks)
    const agents = taskAgents(state, worker.worker_id)
    const label = worker.title || worker.worker_id
    return (
      <li key={worker.worker_id}>
        <section aria-label={`Worker ${label}`} className="card space-y-2 p-3">
          <div className="flex items-center gap-2">
            <button
              className="min-w-0 flex-1 truncate text-left font-medium"
              onClick={() => onSelect(worker.worker_id)}
              aria-current={selectedId === worker.worker_id}
              title="Show trace"
            >
              {label}
            </button>
            <StatusMark status={worker.status} />
          </div>
          {worker.goal ? (
            <details className="group">
              <summary className="cursor-pointer truncate font-script text-xs text-ink group-open:whitespace-normal">
                {`Goal v${worker.goal_version}${worker.goal_summary ? ` — ${worker.goal_summary}` : ''}`}
              </summary>
              <div className="mt-1">
                <GoalRevisions workerId={worker.worker_id} goal={worker.goal} version={worker.goal_version} history={worker.goal_versions} />
              </div>
            </details>
          ) : (
            <p className="text-xs text-muted">No goal yet.</p>
          )}
          <h3 className="text-xs font-semibold text-muted">Tasks</h3>
          {tree.length === 0 ? (
            <p className="text-xs text-muted">No tasks yet.</p>
          ) : (
            <ul aria-label="Tasks" className="space-y-2">
              {tree.map((node) => (
                <TaskItem key={node.task.id} node={node} top agents={agents} />
              ))}
            </ul>
          )}
          <h3 className="text-xs font-semibold text-muted">Facts</h3>
          {worker.facts.length === 0 ? (
            <p className="text-xs text-muted">No facts yet.</p>
          ) : (
            <ul aria-label="Facts" className="list-disc space-y-1 pl-5">
              {worker.facts.map((fact: WorkFact) => (
                <li key={fact.id}>
                  <span>{fact.statement}</span>
                  {(fact.source || fact.agent_run_id) && (
                    <span className="block text-xs text-muted">
                      {fact.source}
                      {fact.source && fact.agent_run_id && ' · '}
                      {fact.agent_run_id && (
                        <>
                          by <AgentChip id={fact.agent_run_id} />
                        </>
                      )}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      </li>
    )
  }

  return (
    <div className="space-y-2 p-3 text-sm">
      {error && <p role="alert" className="text-danger">{error}</p>}
      {work?.length === 0 && <p className="text-muted">No workers yet.</p>}
      {work && work.length > 0 && <ul className="space-y-3">{work.map(renderWorker)}</ul>}
    </div>
  )
}
