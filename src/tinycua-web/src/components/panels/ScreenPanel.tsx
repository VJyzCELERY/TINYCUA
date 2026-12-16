import { useEffect, useRef, useState } from 'react'
import { api, isMissingRoute, urls } from '../../api/client'
import type { FrameEntry } from '../../api/types'
import type { SessionState } from '../../state/session'
import { StatusMark } from '../StatusMark'
import { useWorkspace } from '../workspaceContext'

/** Role plus the 8-hex suffix of an agent id, e.g. "task_executor 1a2b3c4d". */
function agentLabel(state: SessionState, id: string): string {
  const role = state.agents[id]?.role ?? id.replace(/-[0-9a-f]+$/, '')
  return `${role} ${id.split('-').pop()}`
}

interface Frame {
  id: string
  at: number
  seq: number
  /** Trace step that captured it; only the backend frame list knows (BE-FR-004). */
  messageSeq: number | null
  available: boolean
}

const time = (at: number) => new Date(at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

/** Stream frames merged with the backend list when the server has one. */
function framesOf(state: SessionState, agentId: string | null, listed: FrameEntry[] | null): Frame[] {
  if (!agentId) return []
  const byId = new Map<string, Frame>()
  for (const f of state.frameHistory[agentId] ?? []) byId.set(f.id, { ...f, messageSeq: null, available: true })
  for (const f of listed ?? []) {
    if (f.agent_run_id !== agentId) continue
    byId.set(f.frame_id, { id: f.frame_id, at: f.created_at, seq: f.event_seq, messageSeq: f.message_seq, available: f.available !== false })
  }
  return [...byId.values()].sort((a, b) => a.seq - b.seq)
}

/** Backend frame list, or null on a server without it (falls back to stream frames). */
function useFrameList(sessionId: string, frameCount: number) {
  const [listed, setListed] = useState<FrameEntry[] | null>(null)
  const missing = useRef(false)
  useEffect(() => {
    if (missing.current) return
    let cancelled = false
    api.sessionFrames(sessionId).then(
      (rows) => !cancelled && setListed(rows),
      (e: unknown) => {
        if (isMissingRoute(e)) missing.current = true
      },
    )
    return () => {
      cancelled = true
    }
  }, [sessionId, frameCount])
  return listed
}

/** One agent's virtual display with its frame timeline (FR-010 to FR-012). Each agent has
 * its own display; by default it follows the agent that captured last. */
export function ScreenPanel({ sessionId, state, agentId }: { sessionId: string; state: SessionState; agentId?: string }) {
  const { openTab } = useWorkspace()
  const [chosen, setChosen] = useState<string | null>(agentId ?? null)
  const [picked, setPicked] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const [failed, setFailed] = useState<Set<string>>(() => new Set())
  const frameCount = Object.values(state.frameHistory).reduce((n, f) => n + f.length, 0)
  const listed = useFrameList(sessionId, frameCount)

  const agentIds = [...new Set([...Object.keys(state.frames), ...(listed ?? []).map((f) => f.agent_run_id)])]
  const shown = chosen && agentIds.includes(chosen) ? chosen : (state.frameAgent ?? agentIds.at(-1) ?? null)
  const frames = framesOf(state, shown, listed)
  const current = frames.find((f) => f.id === picked) ?? frames.at(-1) ?? null
  const following = !frames.some((f) => f.id === picked)
  const key = `${current?.id ?? 'latest'}:${tick}`
  const src = current ? urls.frame(current.id) : `${urls.screen(sessionId)}?t=${tick}`
  const broken = failed.has(key) || (current !== null && !current.available)
  const markFailed = (k: string) => setFailed((prev) => new Set(prev).add(k))

  const agent = shown ? state.agents[shown] : undefined
  const waiting = Object.values(state.approvals).filter((a) => a.status === 'pending' && a.agentId === shown).length

  return (
    <div className="space-y-2 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        {agentIds.length > 0 && (
          <label className="flex items-center gap-1">
            <span className="text-muted">Screen of</span>
            <select
              className="select select-xs"
              value={shown ?? ''}
              onChange={(e) => {
                setChosen(e.target.value)
                setPicked(null)
              }}
            >
              {agentIds.map((id) => (
                <option key={id} value={id}>
                  {agentLabel(state, id)}
                </option>
              ))}
            </select>
          </label>
        )}
        {agent && <StatusMark status={agent.status} />}
        {waiting > 0 && (
          <button className="text-warn underline" onClick={() => document.querySelector<HTMLElement>('[data-pending-approval]')?.focus()}>
            {waiting} waiting for you
          </button>
        )}
        <button className="btn btn-xs ml-auto" onClick={() => setTick((t) => t + 1)}>
          Refresh
        </button>
      </div>
      {broken ? (
        <p className="rounded-lg border border-dashed border-rule p-6 text-center text-muted">
          {current ? 'This frame was pruned; the server no longer keeps its image.' : "No screen yet. An agent's virtual display starts when it uses it."}
        </p>
      ) : (
        <img key={key} src={src} alt="Virtual display" className="w-full rounded-lg border border-rule" onError={() => markFailed(key)} />
      )}
      {current && (
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
          <span>Captured {time(current.at)}</span>
          {current.messageSeq !== null && shown && (
            <button className="text-action underline" onClick={() => openTab('trace', shown)}>
              Show step in Trace
            </button>
          )}
          {!following && (
            <button className="btn btn-xs ml-auto" onClick={() => setPicked(null)}>
              Latest
            </button>
          )}
        </div>
      )}
      {frames.length > 0 && (
        <ul aria-label="Frame timeline" className="flex gap-1.5 overflow-x-auto pb-1">
          {frames.map((f, i) => {
            const selected = f.id === current?.id
            const pruned = !f.available || failed.has(`thumb:${f.id}`)
            return (
              <li key={f.id} className="shrink-0">
                <button
                  aria-label={`Frame ${i + 1}, ${time(f.at)}${pruned ? ', pruned' : ''}`}
                  aria-current={selected ? 'true' : undefined}
                  className={`block h-14 w-20 overflow-hidden rounded-md border-2 ${selected ? 'border-action' : 'border-rule'}`}
                  onClick={() => setPicked(f.id)}
                >
                  {pruned ? (
                    <span className="grid h-full place-items-center text-[10px] text-muted">Pruned</span>
                  ) : (
                    <img src={urls.frame(f.id)} alt="" loading="lazy" className="h-full w-full object-cover" onError={() => markFailed(`thumb:${f.id}`)} />
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
