import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Session } from '../api/types'
import { nextRailStatus, type RailStatus } from '../state/rail'
import { isActive } from '../state/session'

const REFRESH_MS = 30_000
/** Sessions with a live agent are polled faster, so the finished dot shows soon after. */
const LIVE_REFRESH_MS = 5_000
/** Sessions polled per round, most recent first. */
const MAX_POLLED = 25
const CONCURRENCY = 4

async function statusOf(id: string): Promise<RailStatus> {
  const [pending, questions, agents] = await Promise.all([
    api.pendingApprovals(id),
    // An older server has no question route: count none.
    api.pendingQuestions(id).catch(() => []),
    api.listAgents(id),
  ])
  return { pending: pending.length + questions.length, live: agents.filter((a) => isActive(a.status)).length }
}

/**
 * Pending approvals and live agents for sessions other than the open one, refreshed on
 * focus and every 30 s (design.md, Data Model: session rail pending counts).
 */
export function useRailStatus(sessions: Session[], openId: string | null) {
  const [status, setStatus] = useState<Record<string, RailStatus>>({})
  const [shownId, setShownId] = useState(openId)
  // Opening a session clears its marks: its own view shows what it is doing.
  if (shownId !== openId) {
    setShownId(openId)
    if (openId && status[openId]) {
      const { [openId]: _seen, ...rest } = status
      setStatus(rest)
    }
  }
  const liveKey = Object.keys(status).filter((id) => id !== openId && status[id].live > 0).join('\n')

  useEffect(() => {
    let cancelled = false
    async function poll(ids: string[]) {
      const queue = [...ids]
      const workers = Array.from({ length: CONCURRENCY }, async () => {
        for (let id = queue.shift(); id; id = queue.shift()) {
          try {
            const st = await statusOf(id)
            if (!cancelled) setStatus((prev) => ({ ...prev, [id]: nextRailStatus(prev[id], st) }))
          } catch {
            // Count request failed: the session shows without a badge.
          }
        }
      })
      await Promise.all(workers)
    }
    const others = sessions.filter((s) => s.id !== openId).slice(0, MAX_POLLED).map((s) => s.id)
    const refresh = () => poll(others)
    refresh()
    const timer = setInterval(refresh, REFRESH_MS)
    window.addEventListener('focus', refresh)
    return () => {
      cancelled = true
      clearInterval(timer)
      window.removeEventListener('focus', refresh)
    }
  }, [sessions, openId])

  useEffect(() => {
    if (!liveKey) return
    let cancelled = false
    const timer = setInterval(async () => {
      for (const id of liveKey.split('\n')) {
        try {
          const st = await statusOf(id)
          if (!cancelled) setStatus((prev) => ({ ...prev, [id]: nextRailStatus(prev[id], st) }))
        } catch {
          // Count request failed: keep the last known state.
        }
      }
    }, LIVE_REFRESH_MS)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [liveKey])

  return status
}
