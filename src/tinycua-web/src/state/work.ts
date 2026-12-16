/** Helpers for the workers' task lists. */
import type { WorkTask } from '../api/types'

export interface TaskNode {
  task: WorkTask
  children: TaskNode[]
}

/** Nest tasks by `parent_id`, keeping order; tasks with unknown parents become roots. */
export function taskTree(tasks: WorkTask[]): TaskNode[] {
  const nodes = new Map(tasks.map((t) => [t.id, { task: t, children: [] as TaskNode[] }]))
  const roots: TaskNode[] = []
  for (const node of nodes.values()) {
    const parent = node.task.parent_id === null ? undefined : nodes.get(node.task.parent_id)
    ;(parent ? parent.children : roots).push(node)
  }
  return roots
}
