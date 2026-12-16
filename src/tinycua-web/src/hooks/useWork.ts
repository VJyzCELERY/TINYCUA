import { useEffect, useRef, useState } from 'react'
import { api, errorMessage } from '../api/client'
import type { WorkerWork } from '../api/types'

/** Wait this long after the last work change before refetching. */
const REFRESH_DEBOUNCE_MS = 500

/** Workers' goals, tasks and facts, refetched (debounced) whenever `version` moves. */
export function useWork(sessionId: string, version: number) {
  const [work, setWork] = useState<WorkerWork[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const openedAt = useRef(version)

  useEffect(() => {
    let cancelled = false
    const delay = version === openedAt.current ? 0 : REFRESH_DEBOUNCE_MS
    const timer = setTimeout(() => {
      api.sessionWork(sessionId).then(
        (rows) => {
          if (cancelled) return
          setWork(rows)
          setError(null)
        },
        (e: unknown) => !cancelled && setError(errorMessage(e)),
      )
    }, delay)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [sessionId, version])

  return { work, error }
}
