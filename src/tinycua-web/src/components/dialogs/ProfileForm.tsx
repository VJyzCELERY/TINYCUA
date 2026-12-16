import { useId, useState, type FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import type { ModelProfile, ModelProfileInput } from '../../api/types'
import { Field } from './Dialog'

interface Props {
  profile: ModelProfile | null
  onSaved: (profile: ModelProfile) => void
  onCancel: () => void
}

/** Create or edit a model profile; "Fetch models" lists the endpoint's models. */
export function ProfileForm({ profile, onSaved, onCancel }: Props) {
  const listId = useId()
  const [form, setForm] = useState<ModelProfileInput>({
    name: profile?.name ?? '',
    base_url: profile?.base_url ?? 'http://127.0.0.1:9091/v1',
    model: profile?.model ?? '',
    api_key: '',
    supports_vision: profile?.supports_vision ?? false,
    max_context: profile?.max_context ?? 32768,
  })
  const [models, setModels] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)

  const set = (patch: Partial<ModelProfileInput>) => setForm((f) => ({ ...f, ...patch }))

  async function fetchModels() {
    if (!profile) return
    setError(null)
    try {
      setModels((await api.profileModels(profile.id)).models)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    const body = { ...form }
    if (!body.api_key) delete body.api_key
    try {
      onSaved(await (profile ? api.updateProfile(profile.id, body) : api.createProfile(body)))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <form onSubmit={submit} className="card space-y-3 p-3">
      <Field label="Name">
        <input className="input" required value={form.name} onChange={(e) => set({ name: e.target.value })} />
      </Field>
      <Field label="Base URL" hint="OpenAI-compatible endpoint, e.g. http://127.0.0.1:9091/v1">
        <input className="input font-mono" required value={form.base_url} onChange={(e) => set({ base_url: e.target.value })} />
      </Field>
      <Field label="Model">
        <span className="flex gap-2">
          <input
            className="input font-mono"
            required
            list={listId}
            aria-label="Model"
            value={form.model}
            onChange={(e) => set({ model: e.target.value })}
          />
          <button type="button" className="btn" onClick={fetchModels} disabled={!profile} title={profile ? '' : 'Save the profile first'}>
            Fetch models
          </button>
        </span>
        <datalist id={listId}>
          {models.map((m) => (
            <option key={m} value={m} />
          ))}
        </datalist>
      </Field>
      {models.length > 0 && <p className="text-xs text-muted">{models.length} models available; pick one in the Model field.</p>}
      <Field
        label="API key"
        hint={profile?.has_api_key ? 'A key is stored. Leave this blank to keep it, or type a new one to replace it.' : 'No key stored. Optional: leave blank if the endpoint needs none.'}
      >
        <input
          className="input"
          type="password"
          autoComplete="off"
          value={form.api_key ?? ''}
          onChange={(e) => set({ api_key: e.target.value })}
        />
      </Field>
      <div className="flex gap-4">
        <Field label="Max context">
          <input
            className="input w-32"
            type="number"
            min={1}
            value={form.max_context}
            onChange={(e) => set({ max_context: Number(e.target.value) })}
          />
        </Field>
        <label className="flex items-center gap-2 pt-5 text-sm">
          <input type="checkbox" checked={form.supports_vision} onChange={(e) => set({ supports_vision: e.target.checked })} />
          Supports vision
        </label>
      </div>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" className="btn btn-ghost" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary">
          Save profile
        </button>
      </div>
    </form>
  )
}
