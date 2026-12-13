import { useEffect, useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { ApprovalMode, ModelProfile, Session, SessionInput, Settings } from '../../api/types'

const MODES: { value: ApprovalMode; label: string; hint: string }[] = [
  { value: 'ask', label: 'Ask', hint: 'Stops before a tool makes real changes and waits for you.' },
  { value: 'yolo', label: 'YOLO', hint: 'Runs every tool call without asking.' },
]

export const DEFAULT_PROFILE_KEY = 'tinycua-default-profile'

/** YOLO confirmation for the open session (FR-052). */
export function yoloConfirmText(pending: number): string {
  const waiting =
    pending > 0
      ? ` ${pending} pending ${pending === 1 ? 'approval stays' : 'approvals stay'} pending and still ${pending === 1 ? 'needs' : 'need'} your decision.`
      : ''
  return `Switch this session to YOLO? New gated tool calls from all agents, including running ones, will run without asking.${waiting}`
}

function ModeChoice({ label, name, value, onChange }: { label: string; name: string; value: ApprovalMode | undefined; onChange: (v: ApprovalMode) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="space-y-1.5 text-sm">
      <span className="label block">{label}</span>
      {MODES.map((m) => (
        <label key={m.value} className="flex items-start gap-2">
          <input type="radio" name={name} className="mt-1" checked={value === m.value} onChange={() => onChange(m.value)} />
          <span>
            <span className="font-semibold">{m.label}</span> <span className="text-muted">{m.hint}</span>
          </span>
        </label>
      ))}
    </div>
  )
}

interface Props {
  session: Session | null
  onUpdateSession: (patch: SessionInput) => Promise<void> | void
  profiles: ModelProfile[]
  /** Pending approvals in the open session, for the YOLO confirmation. */
  pending?: number
}

/** The open session's title and approval mode, its workdir, and new-session defaults (FR-020). */
export function SessionSettings({ session, onUpdateSession, profiles, pending = 0 }: Props) {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [title, setTitle] = useState(session?.title ?? '')
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [defaultProfile, setDefaultProfile] = useState(() => localStorage.getItem(DEFAULT_PROFILE_KEY) ?? '')

  useEffect(() => {
    api.getSettings().then(setSettings, (e: unknown) => setError(errorMessage(e)))
  }, [])

  async function setSessionMode(mode: ApprovalMode) {
    if (mode === 'yolo' && !window.confirm(yoloConfirmText(pending))) return
    setError(null)
    try {
      await onUpdateSession({ approval_mode: mode })
      setStatus(mode === 'ask' ? 'Ask applies from the next gated call.' : 'YOLO is on for this session.')
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function saveDefaultMode(mode: ApprovalMode) {
    if (mode === 'yolo' && !window.confirm('Switch new sessions to YOLO? Their tool calls will run without asking.')) return
    setError(null)
    setStatus(null)
    try {
      const stored = await api.putSettings({ default_approval_mode: mode })
      setSettings((s) => (s ? { ...s, default_approval_mode: stored.default_approval_mode } : stored))
      setStatus('Saved')
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  function saveTitle() {
    if (!session || title.trim() === session.title) return
    if (!title.trim()) {
      setError('Title cannot be empty')
      return
    }
    Promise.resolve(onUpdateSession({ title: title.trim() })).then(() => setStatus('Saved'), (e: unknown) => setError(errorMessage(e)))
  }

  function chooseDefaultProfile(id: string) {
    setDefaultProfile(id)
    if (id) localStorage.setItem(DEFAULT_PROFILE_KEY, id)
    else localStorage.removeItem(DEFAULT_PROFILE_KEY)
    setStatus('Saved')
  }

  return (
    <div className="space-y-5">
      {session && (
        <section aria-label="This session" className="space-y-3">
          <h3 className="font-semibold">This session</h3>
          <label className="block space-y-1 text-sm">
            <span className="label">Title</span>
            <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} onBlur={saveTitle} onKeyDown={(e) => e.key === 'Enter' && saveTitle()} />
          </label>
          <ModeChoice label="This session" name="session-mode" value={session.approval_mode} onChange={setSessionMode} />
          <div className="text-sm">
            <span className="label block">Working directory</span>
            <code className="font-mono text-xs break-all">{session.workdir}</code>
            <span className="block text-xs text-muted">Fixed when the session was created.</span>
          </div>
        </section>
      )}
      <section aria-label="New session defaults" className="space-y-3">
        <h3 className="font-semibold">New session defaults</h3>
        {settings && <ModeChoice label="Default for new sessions" name="default-mode" value={settings.default_approval_mode} onChange={saveDefaultMode} />}
        <label className="block space-y-1 text-sm">
          <span className="label">Default model profile</span>
          <select className="input" value={defaultProfile} onChange={(e) => chooseDefaultProfile(e.target.value)}>
            <option value="">Last used</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      </section>
      {status && (
        <p role="status" className="text-sm text-muted">
          {status}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
