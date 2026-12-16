/** Goal revision colours, line markers and the page-lifetime goal cache (style.md §2.4). */

export interface Revision {
  /** Display name, e.g. "Pink" or "Double Blue". */
  name: string
  /** Light-mode tint and dark-mode band edge. */
  colour: string
  /** Dark-mode 18% tint on `sheet`. */
  darkTint: string
}

const SEQUENCE: { name: string; colour: string; darkTint: string }[] = [
  { name: 'White', colour: '#FFFFFF', darkTint: '#475068' },
  { name: 'Blue', colour: '#BFD7F2', darkTint: '#3C4966' },
  { name: 'Pink', colour: '#F6C6D0', darkTint: '#464660' },
  { name: 'Yellow', colour: '#F7E58A', darkTint: '#464C53' },
  { name: 'Green', colour: '#C8E6B5', darkTint: '#3D4C5B' },
  { name: 'Goldenrod', colour: '#E9B949', darkTint: '#434447' },
  { name: 'Buff', colour: '#EAD9B5', darkTint: '#444A5B' },
  { name: 'Salmon', colour: '#F4B6A0', darkTint: '#454357' },
  { name: 'Cherry', colour: '#E58C9A', darkTint: '#433C56' },
]

const REPEATS = ['', 'Double ', 'Triple ', 'Quadruple ']

/** Revision colour of a goal version; past v8 it wraps from Blue as "Double …". */
export function revisionOf(version: number | null | undefined): Revision {
  const v = version && version > 0 ? Math.floor(version) : 0
  if (v === 0) return SEQUENCE[0]
  const cycle = Math.floor((v - 1) / 8)
  const base = SEQUENCE[((v - 1) % 8) + 1]
  const prefix = REPEATS[cycle] ?? `${cycle + 1}× `
  return { ...base, name: `${prefix}${base.name}` }
}

/** Indices of lines in `next` that are not part of the longest common subsequence with `prev`. */
export function changedLines(prev: string, next: string): Set<number> {
  const a = prev.split('\n')
  const b = next.split('\n')
  const table = Array.from({ length: a.length + 1 }, () => new Uint32Array(b.length + 1))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1])
    }
  }
  const changed = new Set<number>()
  let i = 0
  let j = 0
  while (j < b.length) {
    if (i < a.length && a[i] === b[j]) {
      i++
      j++
    } else if (i < a.length && table[i + 1][j] >= table[i][j + 1]) {
      i++
    } else {
      changed.add(j)
      j++
    }
  }
  return changed
}

export interface GoalVersion {
  version: number
  goal: string
}

// Page-lifetime cache of goal texts seen per worker (design.md, Data Model: Goal history).
const cache = new Map<string, Map<number, string>>()

/** Record a worker's goal text at a version. */
export function rememberGoal(workerId: string, version: number, goal: string): void {
  const versions = cache.get(workerId) ?? new Map<number, string>()
  versions.set(version, goal)
  cache.set(workerId, versions)
}

/** Goal versions seen for a worker while the page was open, ascending. */
export function goalHistory(workerId: string): GoalVersion[] {
  const versions = cache.get(workerId)
  if (!versions) return []
  return [...versions].map(([version, goal]) => ({ version, goal })).sort((x, y) => x.version - y.version)
}
