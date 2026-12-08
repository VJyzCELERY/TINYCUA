import { useState, type FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import type { ApprovalMode, ModelProfile, Session, SessionInput } from '../../api/types'
import { Dialog, Field } from './Dialog'

interface Props {
  profiles: ModelProfile[]
  onClose: () => void
  onCreated: (session: Session) => void
}

/** Create a session; server-side workdir validation errors are shown inline. */
export function NewSessionDialog({ profiles, onClose, onCreated }: Props) {
  const [title, setTitle] = useState('')
  const [workdir, setWorkdir] = useState('')
  const [profileId, setProfileId] = useState(profiles[0]?.id ?? '')
  const [mode, setMode] = useState<ApprovalMode>('ask')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    const input: SessionInput = { approval_mode: mode }
    if (title.trim()) input.title = title.trim()
    if (workdir.trim()) input.workdir = workdir.trim()
    if (profileId) input.model_profile_id = profileId
    setBusy(true)
    setError(null)
    try {
      onCreated(await api.createSession(input))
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
        <Field label="Working directory" hint="Existing writable directory. Leave empty for a new workspace.">
          <input
            className="input font-mono"
            value={workdir}
            onChange={(e) => setWorkdir(e.target.value)}
            aria-invalid={error !== null}
            placeholder="/home/me/project"
          />
        </Field>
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
        <fieldset className="text-sm">
          <legend className="label">Approval mode</legend>
          {(['ask', 'yolo'] as const).map((value) => (
            <label key={value} className="mr-4 inline-flex items-center gap-1">
              <input type="radio" name="mode" checked={mode === value} onChange={() => setMode(value)} />
              {value === 'ask' ? 'Ask before real changes' : 'YOLO (auto-approve)'}
            </label>
          ))}
        </fieldset>
        {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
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
