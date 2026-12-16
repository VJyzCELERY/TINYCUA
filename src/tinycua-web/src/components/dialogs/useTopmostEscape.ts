import { useEffect, useRef } from 'react'

/** Open overlays (dialogs, sheets), newest last. */
const layers: symbol[] = []

/**
 * Closes an overlay on Escape only while it is the topmost one, so a confirmation opened
 * from a dialog or sheet closes alone. Focus returns to where it was when the overlay opened.
 */
export function useTopmostEscape(onClose: () => void) {
  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  }, [onClose])

  useEffect(() => {
    const id = Symbol('overlay')
    layers.push(id)
    const previous = document.activeElement as HTMLElement | null
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && layers.at(-1) === id && close.current()
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      layers.splice(layers.indexOf(id), 1)
      previous?.focus?.()
    }
  }, [])
}
