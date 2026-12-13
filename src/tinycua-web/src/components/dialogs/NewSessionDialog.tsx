import { useState, type FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import type { ModelProfile, Session, SessionInput } from '../../api/types'
import { DEFAULT_PROFILE_KEY } from '../settings/SessionSettings'
import { Dialog, Field } from './Dialog'
import { FolderBrowser } from './FolderBrowser'

const LAST_PROFILE_KEY = 'tinycua-last-profile'

/** Settings default profile, else the last one used, else the first (FR-021). */
function initialProfile(profiles: ModelProfile[]): string {
  const known = (id: string | null) => (id && profiles.some((p) => p.id === id) ? id : null)
  return known(localStorage.getItem(DEFAULT_PROFILE_KEY)) ?? known(localStorage.getItem(LAST_PROFILE_KEY)) ?? profiles[0]?.id ?? ''
}

interface Props {
  profiles: ModelProfile[]
  /** Workdirs of recent sessions with their titles, offered in the folder picker. */
  recentWorkdirs?: { path: string; label: string }[]
  onClose: () => void
  onCreated: (session: Session) => void
}

/** Create a session; it starts in the default approval mode from Settings. */
export function NewSessionDialog({ profiles, recentWorkdirs, onClose, onCreated }: Props) {
  const [title, setTitle] = useState('')
  const [workdir, setWorkdir] = useState('')
  const [profileId, setProfileId] = useState(() => initialProfile(profiles))
  const [browsing, setBrowsing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    const input: SessionInput = {}
    if (title.trim()) input.title = title.trim()
    if (workdir.trim()) input.workdir = workdir.trim()
    if (profileId) input.model_profile_id = profileId
    setBusy(true)
    setError(null)
    try {
      const created = await api.createSession(input)
      if (profileId) localStorage.setItem(LAST_PROFILE_KEY, profileId)
      onCreated(created)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog title="New session" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <Field label="Title">
          <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Untitled" />
        </Field>
        <div className="space-y-1 text-sm">
          <label htmlFor="new-session-workdir" className="label block">
            Working directory
          </label>
          <div className="flex gap-2">
            <input
              id="new-session-workdir"
              className="input font-mono"
              value={workdir}
              onChange={(e) => setWorkdir(e.target.value)}
              aria-invalid={error !== null}
              aria-describedby="new-session-workdir-hint"
              placeholder="/home/me/project"
            />
            <button type="button" className="btn" onClick={() => setBrowsing((b) => !b)} aria-expanded={browsing}>
              Browse…
            </button>
          </div>
          <span id="new-session-workdir-hint" className="block text-xs text-muted">
            Existing writable directory. Leave empty for a new workspace.
          </span>
          {browsing && (
            <FolderBrowser
              start={workdir.trim().startsWith('/') ? workdir.trim() : undefined}
              recent={recentWorkdirs}
              onUse={(path) => {
                setWorkdir(path)
                setBrowsing(false)
              }}
              onClose={() => setBrowsing(false)}
            />
          )}
        </div>
        <Field label="Model profile">
          <select className="input" value={profileId} onChange={(e) => setProfileId(e.target.value)}>
            <option value="">None</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.model})
              </option>
            ))}
          </select>
        </Field>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            Create
          </button>
        </div>
      </form>
    </Dialog>
  )
}
