import { useId, type ReactNode } from 'react'
import { Dialog } from './Dialog'

export interface ConfirmOptions {
  /** The question, as the dialog title: "Delete profile "Local"?". */
  title: string
  /** What happens if the user confirms. */
  message: ReactNode
  /** The confirm button's label, naming the action: "Delete profile". */
  confirmLabel: string
  /** The action is risky or destructive: the confirm button uses the danger style. */
  danger?: boolean
}

/** In-app replacement for `window.confirm`: Cancel is focused, Esc or a click outside cancels. */
export function ConfirmDialog({ title, message, confirmLabel, danger = false, onAnswer }: ConfirmOptions & { onAnswer: (ok: boolean) => void }) {
  const messageId = useId()
  return (
    <Dialog title={title} role="alertdialog" describedBy={messageId} width="sm" onClose={() => onAnswer(false)}>
      <div id={messageId} className="text-sm text-muted">
        {message}
      </div>
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <button type="button" className="btn" data-autofocus onClick={() => onAnswer(false)}>
          Cancel
        </button>
        <button type="button" className={`btn ${danger ? 'btn-danger' : 'btn-primary'}`} onClick={() => onAnswer(true)}>
          {confirmLabel}
        </button>
      </div>
    </Dialog>
  )
}
