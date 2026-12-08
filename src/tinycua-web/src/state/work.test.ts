import { expect, test } from 'vitest'
import type { WorkTask } from '../api/types'
import { taskTree } from './work'

function task(id: number, parent: number | null): WorkTask {
  return { id, parent_id: parent, title: `t${id}`, description: '', status: 'pending', result: '' }
}

test('nests tasks by parent_id in creation order', () => {
  // Condition: two roots; root 1 has a child with its own child; an orphan's
  // parent is missing.
  // Expected: nesting follows parent_id, order is kept, the orphan is a root.
  const tree = taskTree([task(1, null), task(2, 1), task(3, null), task(4, 2), task(5, 1), task(6, 99)])
  expect(tree.map((n) => n.task.id)).toEqual([1, 3, 6])
  expect(tree[0].children.map((n) => n.task.id)).toEqual([2, 5])
  expect(tree[0].children[0].children.map((n) => n.task.id)).toEqual([4])
  expect(tree[1].children).toEqual([])
})
