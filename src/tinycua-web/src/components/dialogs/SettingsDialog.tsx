import { useEffect, useState, type FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import type { ModelProfile, Settings } from '../../api/types'
import { Dialog, Field } from './Dialog'
import { ProfileForm } from './ProfileForm'

interface Props {
  profiles: ModelProfile[]
  onProfilesChanged: () => void
  onClose: () => void
}

/** Global settings and model profile management. */
export function SettingsDialog({ profiles, onProfilesChanged, onClose }: Props) {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [editing, setEditing] = useState<ModelProfile | 'new' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    api.getSettings().then(setSettings, (e: unknown) => setError(errorMessage(e)))
  }, [])

  const set = (patch: Partial<Settings>) => {
    setSaved(false)
    setSettings((s) => (s ? { ...s, ...patch } : s))
  }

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

  async function remove(profile: ModelProfile) {
    if (!window.confirm(`Delete profile "${profile.name}"?`)) return
    setError(null)
    api.deleteProfile(profile.id).then(onProfilesChanged, (e: unknown) => setError(errorMessage(e)))
  }

  return (
    <Dialog title="Settings" onClose={onClose}>
      <section className="mb-6 space-y-2">
        <h3 className="font-medium">Model profiles</h3>
        <ul className="space-y-1 text-sm">
          {profiles.map((p) => (
            <li key={p.id} className="flex items-center gap-2">
              <span className="flex-1">
                {p.name} <code className="text-xs text-neutral-500">{p.model} · {p.base_url}</code>
              </span>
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
              onProfilesChanged()
            }}
          />
        ) : (
          <button className="btn" onClick={() => setEditing('new')}>
            Add profile
          </button>
        )}
      </section>
      {settings && (
        <form onSubmit={save} className="space-y-3">
          <h3 className="font-medium">Runtime</h3>
          <Field label="Max parallel LLM calls" hint="1 to 16. 1 runs agents strictly one at a time.">
            <input
              className="input w-24"
              type="number"
              min={1}
              max={16}
              value={settings.max_parallel_llm}
              onChange={(e) => set({ max_parallel_llm: Number(e.target.value) })}
            />
          </Field>
          <Field label="Max agent iterations" hint="LLM turns per agent run before it stops as failed. 0 = no limit. Applies to agents started after saving.">
            <input
              className="input w-24"
              type="number"
              min={0}
              step={1}
              value={settings.max_iterations}
              onChange={(e) => set({ max_iterations: Number(e.target.value) })}
            />
          </Field>
          <Field label="Max fix rounds per task" hint="Times a Result Reviewer may send a task back for fixes before it must approve or replan. 0 = no limit.">
            <input
              className="input w-24"
              type="number"
              min={0}
              step={1}
              value={settings.max_fix_rounds}
              onChange={(e) => set({ max_fix_rounds: Number(e.target.value) })}
            />
          </Field>
          <Field label="SearXNG URL" hint="Empty disables web search.">
            <input
              className="input font-mono"
              type="url"
              value={settings.searxng_url ?? ''}
              onChange={(e) => set({ searxng_url: e.target.value || null })}
            />
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={settings.allow_private_fetch} onChange={(e) => set({ allow_private_fetch: e.target.checked })} />
            Allow fetching private / loopback addresses
          </label>
          <div className="flex gap-4">
            <Field label="Retention (days)">
              <input className="input w-24" type="number" min={1} value={settings.retention_days} onChange={(e) => set({ retention_days: Number(e.target.value) })} />
            </Field>
            <Field label="Retention (GB)">
              <input className="input w-24" type="number" min={0.1} step="any" value={settings.retention_max_gb} onChange={(e) => set({ retention_max_gb: Number(e.target.value) })} />
            </Field>
          </div>
          <div className="flex items-center justify-end gap-2">
            {saved && <span className="text-sm text-green-600" role="status">Saved</span>}
            <button type="submit" className="btn btn-primary">
              Save settings
            </button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">{error}</p>}
    </Dialog>
  )
}
