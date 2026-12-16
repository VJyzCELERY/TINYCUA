/** File-change summaries for the chat: line counts, per-turn grouping and editor links. */
import type { FileChange, WorkspaceMount } from '../api/types'
import type { ChatItem } from './chat'
import { toMs } from './rail'

export interface FileSummary {
  path: string
  added: number
  removed: number
}

/** Added and removed lines of a unified diff, without its `---`/`+++` headers. */
export function diffStats(diff: string): { added: number; removed: number } {
  let added = 0
  let removed = 0
  for (const line of diff.split('\n')) {
    if (line.startsWith('+++') || line.startsWith('---')) continue
    if (line.startsWith('+')) added++
    else if (line.startsWith('-')) removed++
  }
  return { added, removed }
}

function summarize(changes: FileChange[]): FileSummary[] {
  const byPath = new Map<string, FileSummary>()
  for (const c of changes) {
    const { added, removed } = diffStats(c.diff)
    const row = byPath.get(c.path) ?? { path: c.path, added: 0, removed: 0 }
    byPath.set(c.path, { path: c.path, added: row.added + added, removed: row.removed + removed })
  }
  return [...byPath.values()]
}

/**
 * Files changed in each turn, keyed by the seq of the turn's last item. A turn runs from
 * a user message or worker report to the next; reverted changes are left out.
 */
export function turnFiles(items: ChatItem[], changes: FileChange[]): Map<number, FileSummary[]> {
  const kept = changes.filter((c) => !c.reverted_at).sort((a, b) => toMs(a.created_at) - toMs(b.created_at))
  const starts = items.flatMap((item, i) => (item.kind !== 'assistant' && item.at !== undefined ? [i] : []))
  const cards = new Map<number, FileSummary[]>()
  starts.forEach((start, k) => {
    const next = starts[k + 1]
    const from = toMs(items[start].at!)
    const to = next === undefined ? Infinity : toMs(items[next].at!)
    const files = summarize(kept.filter((c) => toMs(c.created_at) >= from && toMs(c.created_at) < to))
    const last = items[(next ?? items.length) - 1]
    if (files.length > 0 && last.kind === 'assistant') cards.set(last.seq, files)
  })
  return cards
}

export type Editor = 'vscode' | 'cursor' | 'zed' | 'off'

export const EDITOR_NAMES: Record<Exclude<Editor, 'off'>, string> = { vscode: 'VS Code', cursor: 'Cursor', zed: 'Zed' }

/**
 * Editor URL (`vscode://file/<abs path>`) of a changed file, or null without an editor or
 * workdir. With a Docker `mount`, a path under its server folder becomes the host path and
 * any other path, which exists only inside the container, gets null.
 */
export function editorUrl(
  editor: Editor,
  workdir: string | undefined,
  path: string,
  mount?: WorkspaceMount | null,
): string | null {
  if (editor === 'off' || !workdir) return null
  let abs = path.startsWith('/') ? path : `${workdir.replace(/\/+$/, '')}/${path}`
  if (mount) {
    if (!abs.startsWith(`${mount.server_path}/`)) return null
    abs = mount.host_path + abs.slice(mount.server_path.length)
  }
  return `${editor}://file${encodeURI(abs)}`
}
