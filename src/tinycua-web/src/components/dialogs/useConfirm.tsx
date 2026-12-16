import { useCallback, useState, type ReactNode } from 'react'
import { ConfirmDialog, type ConfirmOptions } from './ConfirmDialog'

interface Request extends ConfirmOptions {
  resolve: (ok: boolean) => void
}

/**
 * Ask before an action: `await confirm({...})` resolves true when the user confirms. Render
 * the returned element; it is the dialog while a question is open, otherwise null.
 */
export function useConfirm(): [(options: ConfirmOptions) => Promise<boolean>, ReactNode] {
  const [request, setRequest] = useState<Request | null>(null)
  const confirm = useCallback((options: ConfirmOptions) => new Promise<boolean>((resolve) => setRequest({ ...options, resolve })), [])
  const dialog = request ? (
    <ConfirmDialog
      {...request}
      onAnswer={(ok) => {
        request.resolve(ok)
        setRequest(null)
      }}
    />
  ) : null
  return [confirm, dialog]
}
