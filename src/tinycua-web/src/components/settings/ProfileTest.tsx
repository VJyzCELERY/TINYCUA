import { useEffect, useState } from 'react'
import { api, errorMessage, isMissingRoute } from '../../api/client'
import type { ProfileCheck, ProfileTestResult } from '../../api/types'

let supported: Promise<boolean> | null = null
/** Probe once per page whether the server can test profiles. */
export function profileTestSupported(): Promise<boolean> {
  supported ??= api.profileTestSupported()
  return supported
}

/** Forget the probe result (tests). */
export function resetProfileTestProbe() {
  supported = null
}

function CheckLine({ label, check }: { label: string; check: ProfileCheck }) {
  const state = check.ok === null ? 'Not run' : check.ok ? 'Pass' : 'Fail'
  const tone = check.ok === null ? 'text-muted' : check.ok ? 'text-ink' : 'text-danger'
  return (
    <li className={tone}>
      <span className="font-semibold">{label}:</span> {state}
      {check.latency_ms !== null && <span className="text-muted"> · {check.latency_ms} ms</span>}
      {check.error && <span> · {check.error.message}</span>}
    </li>
  )
}

/** Test a saved profile: does the model answer, and does it return tool calls (FR-060). */
export function ProfileTest({ profileId, version }: { profileId: string; version?: unknown }) {
  const [available, setAvailable] = useState<boolean | null>(null)
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState<ProfileTestResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    profileTestSupported().then((ok) => !cancelled && setAvailable(ok))
    return () => {
      cancelled = true
    }
  }, [])

  // An edited profile drops its old result.
  const [seen, setSeen] = useState(version)
  if (seen !== version) {
    setSeen(version)
    setResult(null)
  }

  if (!available) return null

  function run() {
    setRunning(true)
    setError(null)
    api.testProfile(profileId).then(
      (r) => setResult(r),
      (e: unknown) => {
        if (isMissingRoute(e)) setAvailable(false)
        else setError(errorMessage(e) === 'Cannot reach the TinyCUA server' ? "Couldn't reach TinyCUA" : errorMessage(e))
      },
    ).finally(() => setRunning(false))
  }

  return (
    <div className="text-xs">
      <button type="button" className="btn btn-xs" disabled={running} onClick={run} aria-busy={running}>
        {running ? 'Testing…' : 'Test'}
      </button>
      {result && (
        <ul aria-label="Test results" className="mt-1 space-y-0.5">
          <CheckLine label="Model answers" check={result.chat} />
          <CheckLine label="Tool calls" check={result.tool_call} />
        </ul>
      )}
      {error && (
        <p role="alert" className="mt-1 text-danger">
          {error}{' '}
          <button className="underline" onClick={run}>
            Retry
          </button>
        </p>
      )}
    </div>
  )
}
