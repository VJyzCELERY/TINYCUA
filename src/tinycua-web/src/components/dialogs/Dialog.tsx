import { useEffect, useId, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTopmostEscape } from './useTopmostEscape'

interface Props {
  title: string
  onClose: () => void
  children: ReactNode
  /** `alertdialog` for a question that needs an answer, such as a confirmation. */
  role?: 'dialog' | 'alertdialog'
  /** Id of the element that describes the dialog (its question). */
  describedBy?: string
  /** Panel width; the default suits forms. */
  width?: 'md' | 'sm'
}

/**
 * Modal dialog, rendered over the page: focuses the element marked `data-autofocus`, or else
 * its first control; Esc closes the topmost dialog; focus is restored on close.
 */
export function Dialog({ title, onClose, children, role = 'dialog', describedBy, width = 'md' }: Props) {
  const titleId = useId()
  const panel = useRef<HTMLDivElement>(null)
  useTopmostEscape(onClose)

  useEffect(() => {
    const target =
      panel.current?.querySelector<HTMLElement>('[data-autofocus]') ??
      panel.current?.querySelector<HTMLElement>('input, select, textarea, button')
    target?.focus()
  }, [])

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-scrim/40 p-4" onMouseDown={onClose}>
      <div
        ref={panel}
        role={role}
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={describedBy}
        className={`card max-h-[90vh] w-full overflow-y-auto rounded-2xl p-5 shadow-lg ${width === 'sm' ? 'max-w-md' : 'max-w-2xl'}`}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center">
          <h2 id={titleId} className="flex-1 text-lg font-semibold">
            {title}
          </h2>
          <button className="btn btn-ghost btn-xs" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  )
}

/** Labelled form row. */
export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block space-y-1 text-sm">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="block text-xs text-muted">{hint}</span>}
    </label>
  )
}
