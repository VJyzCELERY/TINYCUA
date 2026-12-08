import { useState } from 'react'
import { urls } from '../../api/client'

/** Latest virtual-display frame; refreshes when a new frame id arrives. */
export function ScreenPanel({ sessionId, frameId }: { sessionId: string; frameId: string | null }) {
  const [tick, setTick] = useState(0)
  const [missingFor, setMissingFor] = useState<string | null>(null)
  const key = `${frameId ?? 'latest'}:${tick}`
  const src = frameId ? urls.frame(frameId) : `${urls.screen(sessionId)}?t=${tick}`

  return (
    <div className="space-y-2 p-3 text-sm">
      <button className="btn btn-xs" onClick={() => setTick((t) => t + 1)}>
        Refresh
      </button>
      {missingFor === key ? (
        <p className="text-neutral-500">No screen yet. The virtual display starts when an agent uses it.</p>
      ) : (
        <img
          key={key}
          src={src}
          alt="Virtual display"
          className="w-full rounded-lg border border-neutral-300 dark:border-neutral-700"
          onError={() => setMissingFor(key)}
        />
      )}
    </div>
  )
}
