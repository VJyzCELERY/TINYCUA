/** Per-browser preferences kept in localStorage, readable from any component. */
import { useSyncExternalStore } from 'react'

export type ChatDetail = 'normal' | 'reasoning' | 'verbose'

/** Each preference: its storage key, default and allowed values. */
export const PREFS = {
  detail: { key: 'tinycua-chat-detail', fallback: 'normal', allowed: ['normal', 'reasoning', 'verbose'] },
  notify: { key: 'tinycua-notify', fallback: 'off', allowed: ['on', 'off'] },
  showTps: { key: 'tinycua-show-tps', fallback: 'on', allowed: ['on', 'off'] },
  railFilter: { key: 'tinycua-rail-filter', fallback: 'all', allowed: ['all', 'need', 'live', 'ended'] },
  editor: { key: 'tinycua-editor', fallback: 'vscode', allowed: ['vscode', 'cursor', 'zed', 'off'] },
} as const

type PrefName = keyof typeof PREFS
export type PrefValue<N extends PrefName> = (typeof PREFS)[N]['allowed'][number]

const listeners = new Set<() => void>()

function subscribe(listener: () => void) {
  listeners.add(listener)
  window.addEventListener('storage', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

/** Stored value, or the default when missing or unknown. */
export function readPref<N extends PrefName>(name: N): PrefValue<N> {
  const { key, fallback, allowed } = PREFS[name]
  const stored = localStorage.getItem(key)
  return ((allowed as readonly string[]).includes(stored ?? '') ? stored : fallback) as PrefValue<N>
}

export function setPref<N extends PrefName>(name: N, value: PrefValue<N>): void {
  localStorage.setItem(PREFS[name].key, value)
  for (const listener of listeners) listener()
}

/** A preference and its setter; every user re-renders when it changes. */
export function usePref<N extends PrefName>(name: N): [PrefValue<N>, (value: PrefValue<N>) => void] {
  const value = useSyncExternalStore(subscribe, () => readPref(name))
  return [value, (next) => setPref(name, next)]
}
