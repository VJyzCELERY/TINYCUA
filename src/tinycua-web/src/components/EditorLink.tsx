import { EDITOR_NAMES, editorUrl } from '../state/changes'
import { usePref } from '../state/prefs'
import { ExternalIcon } from './icons'
import { useWorkspace } from './workspaceContext'

/** Opens a changed file in the editor chosen in Settings; nothing when that is Off. */
export function EditorLink({ path, className = '' }: { path: string; className?: string }) {
  const [editor] = usePref('editor')
  const { workdir, workspaceMount } = useWorkspace()
  if (editor === 'off') return null
  const href = editorUrl(editor, workdir, path, workspaceMount)
  if (!href) {
    if (!workdir || !workspaceMount) return null
    const why = `${path} is only inside the Docker container. Files under ${workspaceMount.server_path} open in ${EDITOR_NAMES[editor]}.`
    return (
      <span title={why} aria-label={why} className={`grid size-7 shrink-0 cursor-help place-items-center rounded-md text-muted opacity-40 ${className}`} onClick={(e) => e.stopPropagation()}>
        <ExternalIcon />
      </span>
    )
  }
  const label = `Open ${path} in ${EDITOR_NAMES[editor]}`
  return (
    <a href={href} aria-label={label} title={label} className={`grid size-7 shrink-0 place-items-center rounded-md text-muted hover:bg-action-soft hover:text-ink ${className}`} onClick={(e) => e.stopPropagation()}>
      <ExternalIcon />
    </a>
  )
}

/** "+12 −3" in the add and danger tones, read as "12 added, 3 removed". */
export function LineCounts({ added, removed, className = '' }: { added: number; removed: number; className?: string }) {
  return (
    <span aria-label={`${added} added, ${removed} removed`} className={`shrink-0 font-mono text-xs tabular-nums ${className}`}>
      {added > 0 && <span className="text-add">+{added}</span>}
      {added > 0 && removed > 0 && ' '}
      {removed > 0 && <span className="text-danger">−{removed}</span>}
    </span>
  )
}
