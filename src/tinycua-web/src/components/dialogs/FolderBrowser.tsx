import { useEffect, useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { FolderListing } from '../../api/types'

interface Props {
  /** Absolute folder to open first; the server's home folder when absent. */
  start?: string
  onUse: (path: string) => void
  onClose: () => void
}

/** Inline browser over the server's folders: open, go up, and use one as the workdir. */
export function FolderBrowser({ start, onUse, onClose }: Props) {
  // An object, so asking for the same folder again reloads it.
  const [target, setTarget] = useState<{ path?: string }>({ path: start })
  const [listing, setListing] = useState<FolderListing | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(true)

  useEffect(() => {
    let live = true
    api.listFolders(target.path).then(
      (next) => {
        if (!live) return
        setListing(next)
        setError(null)
        setPending(false)
      },
      (e: unknown) => {
        if (!live) return
        setError(errorMessage(e))
        setPending(false)
      },
    )
    return () => {
      live = false
    }
  }, [target])

  function go(path: string) {
    setPending(true)
    setTarget({ path })
  }

  return (
    <div className="space-y-2 rounded-lg border border-rule bg-ground p-2" aria-busy={pending}>
      <div className="flex items-center gap-2">
        <button type="button" className="btn btn-xs" onClick={() => listing?.parent && go(listing.parent)} disabled={!listing?.parent}>
          Up
        </button>
        <span className="min-w-0 flex-1 truncate font-mono text-xs" title={listing?.path}>
          {listing?.path ?? 'Loading…'}
        </span>
      </div>
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      {listing && (
        <ul aria-label={`Folders in ${listing.path}`} className="max-h-56 overflow-y-auto rounded-md border border-rule bg-sheet">
          {listing.folders.length === 0 && <li className="px-2 py-1.5 text-xs text-muted">No sub-folders.</li>}
          {listing.folders.map((folder) => (
            <li key={folder.path}>
              <button
                type="button"
                className="flex w-full items-center gap-2 px-2 py-1.5 text-left text-sm hover:bg-action-soft"
                onClick={() => go(folder.path)}
              >
                <span aria-hidden="true" className="text-muted">
                  ▸
                </span>
                <span className="truncate">{folder.name}</span>
              </button>
            </li>
          ))}
          {listing.truncated && <li className="px-2 py-1.5 text-xs text-muted">Only the first 500 folders are shown.</li>}
        </ul>
      )}
      <div className="flex items-center justify-end gap-2">
        {listing && !listing.writable && <span className="text-xs text-warn">Not writable</span>}
        <button type="button" className="btn btn-xs btn-ghost" onClick={onClose}>
          Close
        </button>
        <button
          type="button"
          className="btn btn-xs btn-primary"
          onClick={() => listing && onUse(listing.path)}
          disabled={!listing || !listing.writable || pending}
        >
          Use this folder
        </button>
      </div>
    </div>
  )
}
