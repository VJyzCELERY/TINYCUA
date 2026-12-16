import { useState } from 'react'
import type { FileSummary } from '../../state/changes'
import { EditorLink, LineCounts } from '../EditorLink'
import { CodeIcon } from '../icons'
import { useWorkspace } from '../workspaceContext'

/** Files shown before "Show more". */
const FIRST = 3

/** "Edited N files" card after a turn: each file opens its diff in the Changes tab. */
export function ChangedFiles({ files }: { files: FileSummary[] }) {
  const { openTab } = useWorkspace()
  const [all, setAll] = useState(false)
  const shown = all ? files : files.slice(0, FIRST)
  const added = files.reduce((n, f) => n + f.added, 0)
  const removed = files.reduce((n, f) => n + f.removed, 0)
  const title = `Edited ${files.length} ${files.length === 1 ? 'file' : 'files'}`

  return (
    <section aria-label={title} className="mt-3 overflow-hidden rounded-xl border border-rule text-sm">
      <h3 className="border-b border-rule px-3 py-2 font-medium text-ink">{title}</h3>
      <ul className="py-1">
        {shown.map((f) => {
          const slash = f.path.lastIndexOf('/')
          return (
            <li key={f.path} className="flex items-center gap-1 pr-1.5">
              <button
                className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-3 py-1.5 text-left hover:bg-action-soft"
                aria-label={`Show changes of ${f.path}, ${f.added} added, ${f.removed} removed`}
                title={f.path}
                onClick={() => openTab('changes', f.path)}
              >
                <span className="shrink-0 text-muted">
                  <CodeIcon size={14} />
                </span>
                <span className="min-w-0 flex-1 truncate font-mono text-[13px]">
                  {f.path.slice(slash + 1)}
                  {slash > 0 && <span className="ml-2 text-muted">{f.path.slice(0, slash)}</span>}
                </span>
                <LineCounts added={f.added} removed={f.removed} />
              </button>
              <EditorLink path={f.path} />
            </li>
          )
        })}
      </ul>
      {files.length > FIRST && !all && (
        <button className="px-3 pb-1 text-xs text-muted hover:text-ink" onClick={() => setAll(true)}>
          Show {files.length - FIRST} more
        </button>
      )}
      <div className="flex items-center gap-2 border-t border-rule px-3 py-2">
        <button className="text-action hover:underline" onClick={() => openTab('changes')}>
          View changes
        </button>
        <span className="font-mono text-xs tabular-nums">
          <span className="text-add">+{added}</span> <span className="text-danger">−{removed}</span>
        </span>
      </div>
    </section>
  )
}
