const PENDING = '[data-pending-approval]'

/** Focus the next pending approval card in conversation order, wrapping to the first. */
export function focusNextApproval(): boolean {
  const cards = [...document.querySelectorAll<HTMLElement>(PENDING)]
  if (cards.length === 0) return false
  const current = cards.findIndex((card) => card.contains(document.activeElement))
  const next = cards[(current + 1) % cards.length]
  next.scrollIntoView?.({ block: 'center' })
  next.focus()
  return true
}

function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || target.contentEditable === 'true' || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)
}

/** Plain `A`, outside text fields and open modal dialogs, jumps to the next approval. */
export function isApprovalShortcut(event: KeyboardEvent): boolean {
  if (event.key.toLowerCase() !== 'a' || event.metaKey || event.ctrlKey || event.altKey) return false
  if (isEditable(event.target)) return false
  return document.querySelector('[aria-modal="true"]') === null
}
