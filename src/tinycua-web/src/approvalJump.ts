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
