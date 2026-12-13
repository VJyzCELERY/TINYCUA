import { useEffect, useMemo, useState } from 'react'
import type { GoalVersionEntry } from '../api/types'
import { changedLines, goalHistory, rememberGoal, revisionOf, type GoalVersion } from '../state/revisions'

interface Props {
  workerId: string
  goal: string
  version: number | null
  /** Backend goal history (BE-FR-001); the page-lifetime cache is used without it. */
  history?: GoalVersionEntry[]
}

/** A worker's goal banded in its revision colour, with version chips and changed-line asterisks. */
export function GoalRevisions({ workerId, goal, version, history }: Props) {
  const current = version ?? 0
  const [chosen, setChosen] = useState<number | null>(null)

  useEffect(() => {
    rememberGoal(workerId, current, goal)
  }, [workerId, current, goal])

  const versions: GoalVersion[] = useMemo(() => {
    if (history && history.length > 0) return history.map(({ version: v, goal: g }) => ({ version: v, goal: g }))
    const seen = goalHistory(workerId).filter((entry) => entry.version !== current)
    return [...seen, { version: current, goal }].sort((a, b) => a.version - b.version)
  }, [history, workerId, current, goal])

  const shownVersion = chosen !== null && versions.some((v) => v.version === chosen) ? chosen : current
  const shown = versions.find((v) => v.version === shownVersion) ?? { version: current, goal }
  const previous = versions.find((v) => v.version === shown.version - 1)
  const marks = previous ? changedLines(previous.goal, shown.goal) : new Set<number>()
  const revision = revisionOf(shown.version)
  const lines = shown.goal.split('\n')

  return (
    <section
      aria-label={`Goal, revision ${shown.version}`}
      data-revision={revision.name}
      className="goal-band rounded-lg border border-rule"
      style={{ '--rev': revision.colour, '--rev-dark': revision.darkTint } as React.CSSProperties}
    >
      <div className="flex flex-wrap items-center gap-2 px-3 pt-2 text-xs font-semibold text-ink">
        <span>{`Rev ${shown.version} · ${revision.name}`}</span>
        {shown.version !== current && <span className="font-normal">(current is v{current})</span>}
        {versions.length > 1 && (
          <div role="group" aria-label="Goal versions" className="ml-auto flex flex-wrap gap-1">
            {versions.map((v) => {
              const r = revisionOf(v.version)
              return (
                <button
                  key={v.version}
                  type="button"
                  className="inline-flex items-center gap-1 rounded-md border border-edge bg-sheet px-1.5 py-px font-mono text-[11px] text-ink"
                  aria-pressed={v.version === shown.version}
                  aria-label={`v${v.version} ${r.name}`}
                  onClick={() => setChosen(v.version)}
                >
                  <span aria-hidden className="size-2.5 rounded-sm border border-edge" style={{ background: r.colour }} />v{v.version}
                </button>
              )
            })}
          </div>
        )}
      </div>
      {shown.version > 0 && !previous && <p className="px-3 text-xs text-ink">Changes from v{shown.version - 1} unavailable</p>}
      <ol className="space-y-0.5 py-2 pr-3 font-script text-[15px] leading-snug text-ink">
        {lines.map((line, i) => (
          <li key={i} className="relative pl-6 whitespace-pre-wrap">
            {marks.has(i) && (
              <span aria-label="Changed line" role="img" className="absolute left-2 font-bold">
                *
              </span>
            )}
            {line || ' '}
          </li>
        ))}
      </ol>
    </section>
  )
}
