import { useState } from 'react'
import type { ModelProfile } from '../api/types'
import { ProfileForm } from '../components/dialogs/ProfileForm'
import { ProfileTest } from '../components/settings/ProfileTest'

interface Props {
  /** Profiles changed (one was created). */
  onProfileCreated: () => void
  onNewSession: () => void
}

/** No model profile yet: explain one, create it, test it, then start a session (FR-018). */
export function FirstRun({ onProfileCreated, onNewSession }: Props) {
  const [saved, setSaved] = useState<ModelProfile | null>(null)
  return (
    <main className="mx-auto w-full max-w-xl flex-1 overflow-y-auto px-5 py-12">
      <h1 className="font-display text-4xl text-ink">Welcome to TinyCUA</h1>
      <p className="mt-3 text-base">
        TinyCUA runs a team of agents on a model you host. First, tell it which model to use: a <strong>model profile</strong> is an
        OpenAI-compatible endpoint, the model's name, and how much context it can hold.
      </p>
      {saved ? (
        <section aria-label="Profile saved" className="card mt-6 space-y-3 p-5">
          <p className="font-semibold">Profile "{saved.name}" saved.</p>
          <p className="text-sm text-muted">Test it to check the model answers and can call tools, then start your first session.</p>
          <ProfileTest profileId={saved.id} />
          <button className="btn btn-primary" onClick={onNewSession}>
            Start a session
          </button>
        </section>
      ) : (
        <div className="mt-6">
          <ProfileForm
            profile={null}
            onCancel={() => {}}
            onSaved={(profile) => {
              setSaved(profile)
              onProfileCreated()
            }}
          />
          <p className="mt-2 text-xs text-muted">After saving you can use “Fetch models” in Settings to pick from the endpoint's list.</p>
        </div>
      )}
    </main>
  )
}
