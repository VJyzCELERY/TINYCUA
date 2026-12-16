import { act, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { expect, test, vi } from 'vitest'
import { Dialog } from './Dialog'
import { useConfirm } from './useConfirm'

function Asker({ onAnswer }: { onAnswer: (ok: boolean) => void }) {
  const [confirm, dialog] = useConfirm()
  return (
    <>
      <button onClick={() => confirm({ title: 'Switch to YOLO?', message: 'Tools run without asking.', confirmLabel: 'Switch to YOLO', danger: true }).then(onAnswer)}>
        Ask
      </button>
      {dialog}
    </>
  )
}

test('confirm opens an in-app dialog and resolves true on its confirm button', async () => {
  const onAnswer = vi.fn()
  const native = vi.spyOn(window, 'confirm')
  render(<Asker onAnswer={onAnswer} />)
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  const dialog = screen.getByRole('alertdialog', { name: 'Switch to YOLO?' })
  expect(dialog).toHaveTextContent('Tools run without asking.')
  expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Switch to YOLO' })))
  expect(onAnswer).toHaveBeenCalledWith(true)
  expect(screen.queryByRole('alertdialog')).toBeNull()
  expect(native).not.toHaveBeenCalled()
  native.mockRestore()
})

test.each([
  ['Cancel', () => fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))],
  ['Escape', () => fireEvent.keyDown(document, { key: 'Escape' })],
])('%s resolves false and closes', async (_name, dismiss) => {
  const onAnswer = vi.fn()
  render(<Asker onAnswer={onAnswer} />)
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  await act(async () => dismiss())
  expect(onAnswer).toHaveBeenCalledWith(false)
  expect(screen.queryByRole('alertdialog')).toBeNull()
})

test('Escape closes only the confirm, not the dialog it opened from', async () => {
  // Condition: the YOLO confirm opens on top of the session settings dialog.
  // Expected: Escape dismisses the confirm; the settings dialog stays open.
  const onClose = vi.fn()
  function Outer() {
    const [open] = useState(true)
    return open ? (
      <Dialog title="Session settings" onClose={onClose}>
        <Asker onAnswer={vi.fn()} />
      </Dialog>
    ) : null
  }
  render(<Outer />)
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  await act(async () => fireEvent.keyDown(document, { key: 'Escape' }))
  expect(screen.queryByRole('alertdialog')).toBeNull()
  expect(onClose).not.toHaveBeenCalled()
  fireEvent.keyDown(document, { key: 'Escape' })
  expect(onClose).toHaveBeenCalledTimes(1)
})
