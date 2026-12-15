import { EDITOR_NAMES, type Editor } from '../state/changes'
import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { api, errorMessage } from '../api/client'
import type { ApprovalMode, ModelProfile, Session, SessionInput, Settings } from '../api/types'
import { Field } from '../components/dialogs/Dialog'
import { ProfileForm } from '../components/dialogs/ProfileForm'
import { ProfileTest } from '../components/settings/ProfileTest'
import { SessionSettings } from '../components/settings/SessionSettings'
import { notificationsSupported } from '../hooks/notifications'
import { usePref, type ChatDetail } from '../state/prefs'
import type { Theme } from '../theme'

export const SECTIONS = ['session', 'profiles', 'limits', 'web', 'storage', 'notifications', 'display'] as const
export type SettingsSection = (typeof SECTIONS)[number]

const TITLES: Record<SettingsSection, string> = {
  session: 'Session',
  profiles: 'Model profiles',
  limits: 'Limits',
  web: 'Web access',
  storage: 'Storage',
  notifications: 'Notifications',
  display: 'Display',
}

/** When each limit takes effect (FR-057). */
export const APPLIES: Record<string, string> = {
  max_parallel_llm: 'Applies immediately.',
  max_fix_rounds: 'Applies immediately.',
  max_iterations: 'Applies to agent runs started after saving.',
  searxng_url: 'Applies when an agent is next built.',
  allow_private_fetch: 'Applies when an agent is next built.',
  retention_days: 'Applies at the next retention sweep.',
  retention_max_gb: 'Applies at the next retention sweep.',
}

const SAVED: Record<string, string> = {
  limits: 'Saved. Parallel calls and fix rounds apply now; the iteration limit applies to agent runs started from now.',
  web: 'Saved. Applies when an agent is next built.',
  storage: 'Saved. Applies at the next retention sweep.',
}

interface Props {
  section: SettingsSection
  onSection: (section: SettingsSection) => void
  onBack: () => void
  profiles: ModelProfile[]
  sessions: Session[]
  onProfilesChanged: () => void
  session: Session | null
  onUpdateSession: (patch: SessionInput) => Promise<void> | void
  pending?: number
  onApprovalModeChange?: (mode: ApprovalMode) => void
  theme: Theme
  onThemeChange: (theme: Theme) => void
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="card space-y-4 p-5">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  )
}

function Switch({ label, checked, onChange, hint, disabled }: { label: string; checked: boolean; onChange: (v: boolean) => void; hint?: string; disabled?: boolean }) {
  return (
    <label className="flex items-start gap-3 text-sm">
      <input type="checkbox" role="switch" className="mt-0.5 size-4" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <span className="font-semibold">{label}</span>
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  )
}

/** Runtime settings form for one section (limits, web, storage), saved with the section's apply-time wording. */
function SettingsForm({ section, children }: { section: 'limits' | 'web' | 'storage'; children: (s: Settings, set: (p: Partial<Settings>) => void) => ReactNode }) {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.getSettings().then(setSettings, (e: unknown) => setError(errorMessage(e)))
  }, [])

  async function save(event: FormEvent) {
    event.preventDefault()
    if (!settings) return
    setError(null)
    try {
      setSettings(await api.putSettings(settings))
      setSaved(true)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <form onSubmit={save} className="space-y-4">
      {settings && children(settings, (p) => (setSaved(false), setSettings((s) => (s ? { ...s, ...p } : s))))}
      <div className="flex items-center justify-end gap-3">
        {saved && (
          <span role="status" className="text-sm text-muted">
            {SAVED[section]}
          </span>
        )}
        <button type="submit" className="btn btn-primary" disabled={!settings}>
          Save
        </button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </form>
  )
}

function NumberField({ label, value, onChange, min, step, hint, name }: { label: string; value: number; onChange: (n: number) => void; min: number; step?: string | number; hint: string; name: string }) {
  return (
    <Field label={label} hint={`${hint} ${APPLIES[name]}`}>
      <input className="input w-28" type="number" min={min} step={step ?? 1} value={value} onChange={(e) => onChange(Number(e.target.value))} />
    </Field>
  )
}

function NotificationsSection() {
  const [notify, setNotify] = usePref('notify')
  const supported = notificationsSupported()
  const [permission, setPermission] = useState(() => (supported ? Notification.permission : 'denied'))
  const reason = !supported
    ? "This browser doesn't support notifications."
    : permission === 'denied'
      ? 'Notifications are blocked for this site in your browser settings. Allow them there, then turn this on.'
      : null

  async function toggle(on: boolean) {
    if (!on) return setNotify('off')
    const result = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission()
    setPermission(result)
    setNotify(result === 'granted' ? 'on' : 'off')
  }

  return (
    <div className="space-y-2">
      <Switch
        label="Notify me while this tab is in the background"
        hint="For approvals waiting, workers finishing and agents failing in the open session. At most one notification per session every 10 seconds."
        checked={notify === 'on' && permission === 'granted'}
        disabled={!!reason}
        onChange={toggle}
      />
      {reason && <p className="text-sm text-warn">{reason}</p>}
    </div>
  )
}

const DETAILS: { value: ChatDetail; label: string }[] = [
  { value: 'normal', label: 'Normal' },
  { value: 'reasoning', label: 'Reasoning' },
  { value: 'verbose', label: 'Verbose' },
]

const EDITORS: { value: Editor; label: string }[] = [
  ...(Object.entries(EDITOR_NAMES) as [Editor, string][]).map(([value, label]) => ({ value, label })),
  { value: 'off', label: 'Off' },
]

function DisplaySection({ theme, onThemeChange }: { theme: Theme; onThemeChange: (t: Theme) => void }) {
  const [showTps, setShowTps] = usePref('showTps')
  const [detail, setDetail] = usePref('detail')
  const [editor, setEditor] = usePref('editor')
  return (
    <div className="space-y-4">
      <div role="radiogroup" aria-label="Conversation detail" className="space-y-1 text-sm">
        <span className="label block">Conversation detail</span>
        {DETAILS.map((d) => (
          <label key={d.value} className="mr-4 inline-flex items-center gap-1.5">
            <input type="radio" name="detail" checked={detail === d.value} onChange={() => setDetail(d.value)} />
            {d.label}
          </label>
        ))}
        <p className="text-xs text-muted">Reasoning expands the model's thinking. Verbose also expands every tool call.</p>
      </div>
      <div role="radiogroup" aria-label="Open files in" className="space-y-1 text-sm">
        <span className="label block">Open files in</span>
        {EDITORS.map((e) => (
          <label key={e.value} className="mr-4 inline-flex items-center gap-1.5">
            <input type="radio" name="editor" checked={editor === e.value} onChange={() => setEditor(e.value)} />
            {e.label}
          </label>
        ))}
        <p className="text-xs text-muted">The ↗ beside a changed file opens it in this editor. It must be installed on this computer.</p>
      </div>
      <Switch label="Show generation speed (tokens/s)" hint="Hides speed readouts everywhere. Token counts stay." checked={showTps === 'on'} onChange={(on) => setShowTps(on ? 'on' : 'off')} />
      <div role="radiogroup" aria-label="Theme" className="space-y-1 text-sm">
        <span className="label block">Theme</span>
        {(['light', 'dark'] as const).map((t) => (
          <label key={t} className="mr-4 inline-flex items-center gap-1.5">
            <input type="radio" name="theme" checked={theme === t} onChange={() => onThemeChange(t)} />
            {t === 'light' ? 'Light' : 'Dark'}
          </label>
        ))}
      </div>
    </div>
  )
}

function ProfilesSection({ profiles, sessions, onChanged }: { profiles: ModelProfile[]; sessions: Session[]; onChanged: () => void }) {
  const [editing, setEditing] = useState<ModelProfile | 'new' | null>(null)
  const [error, setError] = useState<string | null>(null)

  function remove(profile: ModelProfile) {
    const using = sessions.filter((s) => s.model_profile_id === profile.id).map((s) => `"${s.title || 'Untitled'}"`)
    const who = using.length ? ` Sessions using it: ${using.join(', ')}. They will have no model until you choose one.` : ' No session uses it.'
    if (!window.confirm(`Delete profile "${profile.name}"?${who}`)) return
    setError(null)
    api.deleteProfile(profile.id).then(onChanged, (e: unknown) => setError(errorMessage(e)))
  }

  return (
    <div className="space-y-3">
      {profiles.length === 0 && (
        <div className="text-sm">
          <p>No model profiles yet.</p>
          <p className="text-xs text-muted">A profile is a model endpoint agents talk to: its URL, model name and context window.</p>
        </div>
      )}
      <ul className="divide-y divide-rule text-sm">
        {profiles.map((p) => (
          <li key={p.id} className="flex flex-wrap items-start gap-2 py-2">
            <div className="min-w-0 flex-1">
              <div className="font-semibold">{p.name}</div>
              <code className="block truncate text-xs text-muted">
                {p.model} · {p.base_url}
              </code>
              <span className="text-xs text-muted">
                {p.has_api_key ? 'API key stored' : 'No API key'} · {p.supports_vision ? 'vision' : 'text only'} · {p.max_context.toLocaleString()} tokens
              </span>
              <div className="mt-1">
                <ProfileTest profileId={p.id} version={`${p.base_url}|${p.model}|${p.has_api_key}`} />
              </div>
            </div>
            <button className="btn btn-xs" onClick={() => setEditing(p)}>
              Edit
            </button>
            <button className="btn btn-xs btn-danger" onClick={() => remove(p)} aria-label={`Delete ${p.name}`}>
              Delete
            </button>
          </li>
        ))}
      </ul>
      {editing ? (
        <ProfileForm
          key={editing === 'new' ? 'new' : editing.id}
          profile={editing === 'new' ? null : editing}
          onCancel={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            onChanged()
          }}
        />
      ) : (
        <button className="btn" onClick={() => setEditing('new')}>
          Add profile
        </button>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}

/** Settings as a page with sections (`#/settings/<section>`), replacing the modal (FR-020). */
export function SettingsPage(props: Props) {
  const { section, onSection } = props
  let body: ReactNode
  switch (section) {
    case 'session':
      body = <SessionSettings session={props.session} onUpdateSession={props.onUpdateSession} profiles={props.profiles} pending={props.pending} onApprovalModeChange={props.onApprovalModeChange} />
      break
    case 'profiles':
      body = <ProfilesSection profiles={props.profiles} sessions={props.sessions} onChanged={props.onProfilesChanged} />
      break
    case 'limits':
      body = (
        <SettingsForm section="limits">
          {(s, set) => (
            <>
              <NumberField name="max_parallel_llm" label="Max parallel LLM calls" min={1} value={s.max_parallel_llm} onChange={(n) => set({ max_parallel_llm: n })} hint="1 to 16. 1 runs agents strictly one at a time." />
              <NumberField name="max_iterations" label="Max agent iterations" min={0} value={s.max_iterations} onChange={(n) => set({ max_iterations: n })} hint="LLM turns per agent run before it stops as failed. 0 = no limit." />
              <NumberField name="max_fix_rounds" label="Max fix rounds per task" min={0} value={s.max_fix_rounds} onChange={(n) => set({ max_fix_rounds: n })} hint="Times a Result Reviewer may send a task back before it must approve or replan. 0 = no limit." />
            </>
          )}
        </SettingsForm>
      )
      break
    case 'web':
      body = (
        <SettingsForm section="web">
          {(s, set) => (
            <>
              <Field label="SearXNG URL" hint={`Empty disables web search. ${APPLIES.searxng_url}`}>
                <input className="input font-mono" type="url" value={s.searxng_url ?? ''} onChange={(e) => set({ searxng_url: e.target.value || null })} />
              </Field>
              <Switch label="Allow fetching private and loopback addresses" hint={APPLIES.allow_private_fetch} checked={s.allow_private_fetch} onChange={(v) => set({ allow_private_fetch: v })} />
            </>
          )}
        </SettingsForm>
      )
      break
    case 'storage':
      body = (
        <SettingsForm section="storage">
          {(s, set) => (
            <>
              <NumberField name="retention_days" label="Keep sessions for (days)" min={1} value={s.retention_days} onChange={(n) => set({ retention_days: n })} hint="Older screen frames and logs are removed." />
              <NumberField name="retention_max_gb" label="Storage limit (GB)" min={0.1} step="any" value={s.retention_max_gb} onChange={(n) => set({ retention_max_gb: n })} hint="Oldest data is removed past this size." />
              <p className="text-xs text-muted">Files attached to messages are stored in each session's workdir under .tinycua/attachments and are not removed automatically.</p>
            </>
          )}
        </SettingsForm>
      )
      break
    case 'notifications':
      body = <NotificationsSection />
      break
    case 'display':
      body = <DisplaySection theme={props.theme} onThemeChange={props.onThemeChange} />
      break
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex min-h-13 items-center gap-3 border-b border-rule bg-sheet px-4">
        <button className="btn btn-ghost btn-xs" onClick={props.onBack}>
          ← Back
        </button>
        <h1 className="text-base font-semibold">Settings</h1>
      </header>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto md:flex-row">
        <nav aria-label="Settings sections" className="shrink-0 p-3 md:w-56">
          <ul className="flex gap-1 overflow-x-auto md:flex-col">
            {SECTIONS.map((s) => (
              <li key={s}>
                <a
                  href={`#/settings/${s}`}
                  aria-current={s === section ? 'page' : undefined}
                  onClick={(e) => {
                    e.preventDefault()
                    onSection(s)
                  }}
                  className={`block rounded-lg px-3 py-2 text-sm whitespace-nowrap ${s === section ? 'bg-action-soft font-semibold' : 'hover:bg-action-soft'}`}
                >
                  {TITLES[s]}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <main className="min-w-0 flex-1 p-4 md:max-w-3xl">
          <Card title={TITLES[section]}>{body}</Card>
        </main>
      </div>
    </div>
  )
}

/** Session section in a side sheet over the conversation (style.md §6.8). */
export function SettingsOverlay({ onClose, ...props }: { onClose: () => void } & Parameters<typeof SessionSettings>[0]) {
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      previous?.focus?.()
    }
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 bg-scrim/30" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Session settings"
        className="absolute inset-y-0 right-0 w-full max-w-[480px] overflow-y-auto bg-sheet p-5 shadow-lg"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center">
          <h2 className="flex-1 text-lg font-semibold">Session settings</h2>
          <button className="btn btn-ghost btn-xs" onClick={onClose} aria-label="Close" autoFocus>
            ✕
          </button>
        </div>
        <SessionSettings {...props} />
      </div>
    </div>
  )
}
