/** Global keyboard shortcuts (FR-032): one document handler with text-field and overlay guards. */
import { useEffect, useRef } from 'react'

export type Shortcut = 'interrupt' | 'help' | 'palette' | 'sidebar' | 'approval' | `view:${1 | 2 | 3 | 4 | 5}`

export interface KeyContext {
  /** Focus is in a text field. */
  editable: boolean
  /** That text field is the composer. */
  composer: boolean
  /** A dialog, palette, sheet or menu is open. */
  overlay: boolean
}

/** Every shortcut, for the `?` sheet and the command palette. */
export const SHORTCUTS: { keys: string; action: string }[] = [
  { keys: '⌘K / Ctrl+K', action: 'Open the command palette' },
  { keys: '⌘B / Ctrl+B', action: 'Show or hide the session list' },
  { keys: 'A', action: 'Jump to the next pending approval' },
  { keys: 'Esc', action: "Interrupt the main agent's turn (closes an open dialog first)" },
  { keys: '1 – 5', action: 'Open Agents, Tasks, Trace, Changes or Screen' },
  { keys: '?', action: 'Show this list' },
  { keys: 'Enter / Shift+Enter', action: 'Send / new line in the message box' },
]

export function shortcutFor(event: KeyboardEvent, ctx: KeyContext): Shortcut | null {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') return 'palette'
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'b') return 'sidebar'
  if (event.metaKey || event.ctrlKey || event.altKey) return null
  if (event.key === 'Escape') return ctx.overlay || (ctx.editable && !ctx.composer) ? null : 'interrupt'
  if (ctx.editable || ctx.overlay) return null
  if (event.key === '?') return 'help'
  if (event.key.toLowerCase() === 'a') return 'approval'
  if (/^[1-5]$/.test(event.key)) return `view:${Number(event.key) as 1 | 2 | 3 | 4 | 5}`
  return null
}

const OVERLAY = '[aria-modal="true"], [role="menu"], [data-overlay]'

function contextOf(event: KeyboardEvent): KeyContext {
  const target = event.target instanceof HTMLElement ? event.target : null
  const editable = !!target && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
  return {
    editable,
    composer: editable && target?.getAttribute('aria-label') === 'Message',
    overlay: document.querySelector(OVERLAY) !== null,
  }
}

/** Run `onShortcut` for each recognised key press on the document. */
export function useShortcuts(onShortcut: (shortcut: Shortcut, event: KeyboardEvent) => boolean | void) {
  const handler = useRef(onShortcut)
  useEffect(() => {
    handler.current = onShortcut
  })
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented) return
      const shortcut = shortcutFor(event, contextOf(event))
      if (shortcut && handler.current(shortcut, event) !== false) event.preventDefault()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])
}
