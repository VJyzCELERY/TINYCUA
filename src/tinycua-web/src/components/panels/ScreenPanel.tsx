import { useState } from 'react'
import { urls } from '../../api/client'
import type { SessionState } from '../../state/session'

/** Role plus the 8-hex suffix of an agent id, e.g. "task_executor 1a2b3c4d". */
function agentLabel(state: SessionState, id: string): string {
  const role = state.agents[id]?.role ?? id.replace(/-[0-9a-f]+$/, '')
  return `${role} ${id.split('-').pop()}`
}

/** One agent's virtual display; each agent has its own. Defaults to the agent
 * that captured last, and follows new frames as they arrive. */
export function ScreenPanel({ sessionId, state }: { sessionId: string; state: SessionState }) {
  const [chosen, setChosen] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const [missingFor, setMissingFor] = useState<string | null>(null)
  const agentIds = Object.keys(state.frames)
  const shown = chosen && chosen in state.frames ? chosen : state.frameAgent
  const frameId = shown ? state.frames[shown] : null
  const key = `${frameId ?? 'latest'}:${tick}`
  const src = frameId ? urls.frame(frameId) : `${urls.screen(sessionId)}?t=${tick}`

  return (
    <div className="space-y-2 p-3 text-sm">
      <div className="flex items-center gap-2">
        {agentIds.length > 0 && (
          <label className="flex items-center gap-1">
            <span className="text-neutral-500">Screen of</span>
            <select
              className="select select-xs"
              value={shown ?? ''}
              onChange={(e) => setChosen(e.target.value)}
            >
              {agentIds.map((id) => (
                <option key={id} value={id}>
                  {agentLabel(state, id)}
                </option>
              ))}
            </select>
          </label>
        )}
        <button className="btn btn-xs" onClick={() => setTick((t) => t + 1)}>
          Refresh
        </button>
      </div>
      {missingFor === key ? (
        <p className="text-neutral-500">No screen yet. An agent's virtual display starts when it uses it.</p>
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
