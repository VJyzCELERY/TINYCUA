/** Background notifications for the open session (FR-027). */
import { useCallback, useEffect, useRef, useState } from 'react'
import type { StreamEvent } from '../api/types'
import { roleOf, shortId } from '../state/agentIds'
import { readPref } from '../state/prefs'

const GROUP_MS = 10_000

export interface NotificationText {
  title: string
  body: string
  tag: string
}

const agentLabel = (id: string | null) => (id ? `${roleOf(id)} ${shortId(id)}` : 'An agent')

/** Notification for an event, or null when the event is not one we notify on. */
export function notificationFor(event: StreamEvent, sessionTitle: string): NotificationText | null {
  const tag = `tinycua-${event.session_id}`
  const name = sessionTitle || 'TinyCUA'
  const p = event.payload
  if (event.type === 'approval.requested')
    return { title: `${name}: approval needed`, body: `${agentLabel(event.agent_run_id)} wants to run ${String(p.tool ?? 'a tool')}`, tag }
  if (event.type === 'question.asked') {
    const first = (p.questions as { question?: unknown }[] | undefined)?.[0]?.question
    return { title: `${name}: question for you`, body: `${agentLabel(event.agent_run_id)} asks: ${String(first ?? 'a question')}`, tag }
  }
  if (event.type === 'worker.finished')
    return { title: `${name}: worker finished`, body: `${agentLabel(String(p.worker_id ?? event.agent_run_id))} ${String(p.status ?? 'ended')}`, tag }
  if (event.type === 'agent.status' && p.status === 'failed')
    return { title: `${name}: agent failed`, body: `${agentLabel(event.agent_run_id)} failed`, tag }
  return null
}

export function shouldNotify(o: { enabled: boolean; permission: NotificationPermission; hidden: boolean; lastAt: number | undefined; now: number }): boolean {
  if (!o.enabled || o.permission !== 'granted' || !o.hidden) return false
  return o.lastAt === undefined || o.now - o.lastAt >= GROUP_MS
}

export const notificationsSupported = () => typeof window !== 'undefined' && 'Notification' in window

/** Returns an event listener that raises notifications; `onActivate` runs when one is clicked. */
export function useNotifications(sessionTitle: string, onActivate: (event: StreamEvent) => void) {
  const last = useRef<Record<string, number>>({})
  // Replayed history arrives on connect; only events from after the page opened notify.
  const [since] = useState(() => Date.now() / 1000 - 5)
  const activate = useRef(onActivate)
  useEffect(() => {
    activate.current = onActivate
  })
  return useCallback(
    (event: StreamEvent) => {
      if (event.seq === null || event.created_at < since || !notificationsSupported()) return
      const text = notificationFor(event, sessionTitle)
      if (!text) return
      const now = Date.now()
      const ok = shouldNotify({
        enabled: readPref('notify') === 'on',
        permission: Notification.permission,
        hidden: document.hidden,
        lastAt: last.current[event.session_id],
        now,
      })
      if (!ok) return
      last.current[event.session_id] = now
      const n = new Notification(text.title, { body: text.body, tag: text.tag })
      n.onclick = () => {
        window.focus()
        activate.current(event)
        n.close()
      }
    },
    [sessionTitle, since],
  )
}
