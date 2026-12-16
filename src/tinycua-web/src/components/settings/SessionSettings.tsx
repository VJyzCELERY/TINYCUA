import { useEffect, useState } from 'react'
import { api, errorMessage } from '../../api/client'
import type { ApprovalMode, ModelProfile, Session, SessionInput, Settings } from '../../api/types'
import { useConfirm } from '../dialogs/useConfirm'

const MODES: { value: ApprovalMode; label: string; hint: string }[] = [
  { value: 'ask', label: 'Ask', hint: 'Stops before a tool makes real changes and waits for you.' },
  { value: 'yolo', label: 'YOLO', hint: 'Runs every tool call without asking.' },
]

export const DEFAULT_PROFILE_KEY = 'tinycua-default-profile'

/** Body of the YOLO confirmation for the global approval mode (FR-052). */
export function yoloConfirmText(pending: number): string {
  const waiting =
    pending > 0
      ? ` ${pending} pending ${pending === 1 ? 'approval stays' : 'approvals stay'} pending and still ${pending === 1 ? 'needs' : 'need'} your decision.`
      : ''
  return `New gated tool calls from every agent, including running ones, will run without asking.${waiting}`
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
  /** Called after the global approval mode is saved, so the app can mirror it on every session. */
  onApprovalModeChange?: (mode: ApprovalMode) => void
}

/** The open session's title and workdir, the global approval mode, and new-session defaults (FR-020). */
export function SessionSettings({ session, onUpdateSession, profiles, pending = 0, onApprovalModeChange }: Props) {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [title, setTitle] = useState(session?.title ?? '')
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [defaultProfile, setDefaultProfile] = useState(() => localStorage.getItem(DEFAULT_PROFILE_KEY) ?? '')
  const [confirm, confirmDialog] = useConfirm()

  useEffect(() => {
    api.getSettings().then(setSettings, (e: unknown) => setError(errorMessage(e)))
  }, [])

  async function saveApprovalMode(mode: ApprovalMode) {
    if (mode === 'yolo') {
      const ok = await confirm({ title: 'Switch all sessions to YOLO?', message: yoloConfirmText(pending), confirmLabel: 'Switch to YOLO', danger: true })
      if (!ok) return
    }
    setError(null)
    setStatus(null)
    try {
      const stored = await api.putSettings({ default_approval_mode: mode })
      setSettings((s) => (s ? { ...s, default_approval_mode: stored.default_approval_mode } : stored))
      onApprovalModeChange?.(stored.default_approval_mode)
      setStatus(mode === 'ask' ? 'Ask applies to every session from its next gated call.' : 'YOLO is on for every session.')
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
      {confirmDialog}
      {session && (
        <section aria-label="This session" className="space-y-3">
          <h3 className="font-semibold">This session</h3>
          <label className="block space-y-1 text-sm">
            <span className="label">Title</span>
            <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} onBlur={saveTitle} onKeyDown={(e) => e.key === 'Enter' && saveTitle()} />
          </label>
          <div className="text-sm">
            <span className="label block">Working directory</span>
            <code className="font-mono text-xs break-all">{session.workdir}</code>
            <span className="block text-xs text-muted">Fixed when the session was created.</span>
          </div>
        </section>
      )}
      <section aria-label="Approval mode" className="space-y-1.5">
        {settings && <ModeChoice label="Approval mode" name="approval-mode" value={settings.default_approval_mode} onChange={saveApprovalMode} />}
        <p className="text-xs text-muted">Applies to every session, new and existing.</p>
      </section>
      <section aria-label="New session defaults" className="space-y-3">
        <h3 className="font-semibold">New session defaults</h3>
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
