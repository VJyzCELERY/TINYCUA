import { useEffect, useRef, useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { WorkFact, WorkerWork } from '../../api/types'
import type { SessionState } from '../../state/session'
import { taskTree, type TaskNode } from '../../state/work'
import { Markdown } from '../Markdown'
import { StatusBadge } from '../StatusBadge'

/** Wait this long after the last work change before refetching. */
const REFRESH_DEBOUNCE_MS = 500

interface Props {
  sessionId: string
  state: SessionState
  selectedId: string | null
  /** Show a worker's trace. */
  onSelect: (id: string) => void
}

function TaskItem({ node, top = false }: { node: TaskNode; top?: boolean }) {
  const { task } = node
  const card = top ? 'rounded-md border border-neutral-200 px-2 py-1.5 dark:border-neutral-800' : ''
  return (
    <li className={card}>
      <div className="py-1">
        <div className="flex items-start gap-2">
          <span className="min-w-0 flex-1">
            <span className="mr-1 font-mono text-xs text-neutral-500">#{task.id}</span>
            <span className="font-medium">{task.title}</span>
            {task.description && <span className="block text-xs text-neutral-500">{task.description}</span>}
          </span>
          <StatusBadge status={task.status} />
        </div>
        {task.result && (
          <details className="group text-xs text-neutral-600 dark:text-neutral-400">
            <summary className="cursor-pointer truncate group-open:whitespace-pre-wrap">{task.result}</summary>
          </details>
        )}
      </div>
      {node.children.length > 0 && (
        <ul className="ml-3 border-l border-neutral-300 pl-2 dark:border-neutral-700">
          {node.children.map((child) => (
            <TaskItem key={child.task.id} node={child} />
          ))}
        </ul>
      )}
    </li>
  )
}

function factAuthor(fact: WorkFact, state: SessionState): string | null {
  if (!fact.agent_run_id) return null
  return state.agents[fact.agent_run_id]?.role ?? fact.agent_run_id
}

/** Per-worker goal, task tree and facts; refetched while work changes. */
export function TasksPanel({ sessionId, state, selectedId, onSelect }: Props) {
  const [work, setWork] = useState<WorkerWork[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const version = state.workVersion
  const openedAt = useRef(version)

  useEffect(() => {
    let cancelled = false
    const delay = version === openedAt.current ? 0 : REFRESH_DEBOUNCE_MS
    const timer = setTimeout(() => {
      api.sessionWork(sessionId).then(
        (rows) => {
          if (cancelled) return
          setWork(rows)
          setError(null)
        },
        (e: unknown) => !cancelled && setError(errorMessage(e)),
      )
    }, delay)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [sessionId, version])

  function renderWorker(worker: WorkerWork) {
    const tree = taskTree(worker.tasks)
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
            <StatusBadge status={worker.status} />
          </div>
          {worker.goal ? (
            <details className="group">
              <summary className="cursor-pointer truncate text-xs font-semibold text-neutral-500 group-open:whitespace-normal">
                {`Goal v${worker.goal_version}${worker.goal_summary ? ` — ${worker.goal_summary}` : ''}`}
              </summary>
              <Markdown text={worker.goal} />
            </details>
          ) : (
            <p className="text-xs text-neutral-500">No goal yet.</p>
          )}
          <h3 className="text-xs font-semibold text-neutral-500">Tasks</h3>
          {tree.length === 0 ? (
            <p className="text-xs text-neutral-500">No tasks yet.</p>
          ) : (
            <ul aria-label="Tasks" className="space-y-2">
              {tree.map((node) => (
                <TaskItem key={node.task.id} node={node} top />
              ))}
            </ul>
          )}
          <h3 className="text-xs font-semibold text-neutral-500">Facts</h3>
          {worker.facts.length === 0 ? (
            <p className="text-xs text-neutral-500">No facts yet.</p>
          ) : (
            <ul aria-label="Facts" className="list-disc space-y-1 pl-5">
              {worker.facts.map((fact) => {
                const author = factAuthor(fact, state)
                return (
                  <li key={fact.id}>
                    <span>{fact.statement}</span>
                    {(fact.source || author) && (
                      <span className="block text-xs text-neutral-500">
                        {[fact.source, author && `by ${author}`].filter(Boolean).join(' · ')}
                      </span>
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      </li>
    )
  }

  return (
    <div className="space-y-2 p-3 text-sm">
      {error && <p role="alert" className="text-red-600 dark:text-red-400">{error}</p>}
      {work?.length === 0 && <p className="text-neutral-500">No workers yet.</p>}
      {work && work.length > 0 && <ul className="space-y-3">{work.map(renderWorker)}</ul>}
    </div>
  )
}
