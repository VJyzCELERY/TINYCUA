import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api } from '../../api/client'
import type { Attachment, ModelProfile } from '../../api/types'
import { Composer } from './Composer'

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
})

const profile = (id: string, name: string, vision = false) =>
  ({ id, name, model: `${id}-model`, supports_vision: vision, max_context: 32768 }) as ModelProfile

test('the model picker lists profiles with their details and changes the session model', () => {
  const onChange = vi.fn()
  const onManage = vi.fn()
  render(
    <Composer
      busy={false}
      onSend={vi.fn()}
      onStop={vi.fn()}
      model={{ profiles: [profile('p1', 'Local Qwen'), profile('p2', 'Remote', true)], profileId: 'p1', onChange, onManage }}
    />,
  )
  fireEvent.click(screen.getByRole('button', { name: /Model profile: Local Qwen/ }))
  const menu = screen.getByRole('listbox', { name: 'Model profiles' })
  expect(within(menu).getByRole('option', { name: /Local Qwen/ })).toHaveAttribute('aria-selected', 'true')
  expect(within(menu).getByRole('option', { name: /Remote/ })).toHaveTextContent('vision')
  expect(menu).toHaveTextContent('32.8k')
  fireEvent.click(within(menu).getByRole('option', { name: /Remote/ }))
  expect(onChange).toHaveBeenCalledWith('p2')
  expect(screen.getByText('Applies from the next turn. Running agents keep their model.')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /Model profile/ }))
  fireEvent.click(screen.getByRole('button', { name: 'Manage profiles…' }))
  expect(onManage).toHaveBeenCalled()
})

test('shows the approval mode beside the model switch and opens its settings', () => {
  // Condition: an Ask session, then a YOLO session.
  // Expected: a quiet Ask control, then a warning YOLO control; both open session settings.
  const onOpen = vi.fn()
  const model = { profiles: [profile('p1', 'Local Qwen')], profileId: 'p1', onChange: vi.fn() }
  const { rerender } = render(<Composer busy={false} onSend={vi.fn()} onStop={vi.fn()} model={model} approval={{ mode: 'ask', onOpen }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Approval mode: Ask. Open session settings' }))
  expect(onOpen).toHaveBeenCalledTimes(1)
  expect(screen.queryByText(/YOLO/)).toBeNull()
  rerender(<Composer busy={false} onSend={vi.fn()} onStop={vi.fn()} model={model} approval={{ mode: 'yolo', onOpen }} />)
  const yolo = screen.getByRole('button', { name: 'Approval mode: YOLO, tools run without asking. Open session settings' })
  expect(yolo).toHaveClass('text-warn')
  fireEvent.click(yolo)
  expect(onOpen).toHaveBeenCalledTimes(2)
})

test('without profiles the picker links to adding one', () => {
  const onManage = vi.fn()
  render(<Composer busy={false} onSend={vi.fn()} onStop={vi.fn()} model={{ profiles: [], profileId: null, onChange: vi.fn(), onManage }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Add a model profile' }))
  expect(onManage).toHaveBeenCalled()
})

test('a prefill lands in the draft without sending', () => {
  const onSend = vi.fn()
  const { rerender } = render(<Composer busy={false} onSend={onSend} onStop={vi.fn()} />)
  rerender(<Composer busy={false} onSend={onSend} onStop={vi.fn()} prefill={{ text: 'Comment on `a.py` line 3: fix', n: 1 }} />)
  expect(screen.getByRole('textbox', { name: 'Message' })).toHaveValue('Comment on `a.py` line 3: fix')
  expect(onSend).not.toHaveBeenCalled()
})

test('keeps the draft per session across remounts', () => {
  const { unmount } = render(<Composer sessionId="s9" busy={false} onSend={vi.fn()} onStop={vi.fn()} />)
  fireEvent.change(screen.getByRole('textbox', { name: 'Message' }), { target: { value: 'half typed' } })
  unmount()
  render(<Composer sessionId="s9" busy={false} onSend={vi.fn()} onStop={vi.fn()} />)
  expect(screen.getByRole('textbox', { name: 'Message' })).toHaveValue('half typed')
})

test('one button swaps between Send and Stop as a turn starts and ends', () => {
  // Condition: idle, then a turn runs, then it ends.
  // Expected: only Send while idle; only Stop while running (Enter still queues); Send again afterwards.
  const onSend = vi.fn()
  const onStop = vi.fn()
  const { rerender } = render(<Composer busy={false} onSend={onSend} onStop={onStop} />)
  expect(screen.getByRole('button', { name: 'Send' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()

  rerender(<Composer busy onSend={onSend} onStop={onStop} />)
  expect(screen.queryByRole('button', { name: /Send|Queue/ })).toBeNull()
  const box = screen.getByRole('textbox', { name: 'Message' })
  fireEvent.change(box, { target: { value: 'next' } })
  fireEvent.keyDown(box, { key: 'Enter' })
  expect(onSend).toHaveBeenCalledWith('next')
  const stop = screen.getByRole('button', { name: 'Stop' })
  expect(stop).toBeEnabled()
  const now = vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 1000)
  fireEvent.click(stop)
  now.mockRestore()
  expect(onStop).toHaveBeenCalledTimes(1)

  rerender(<Composer busy={false} onSend={onSend} onStop={onStop} />)
  expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
})

test('a click that lands just after Send turned into Stop does not stop the turn', () => {
  // Condition: the user double-clicks Send; the second click arrives right after the turn starts.
  // Expected: that click is ignored; a later deliberate click stops.
  const now = vi.spyOn(performance, 'now').mockReturnValue(1000)
  const onStop = vi.fn()
  const { rerender } = render(<Composer busy={false} onSend={vi.fn()} onStop={onStop} />)
  rerender(<Composer busy onSend={vi.fn()} onStop={onStop} />)
  now.mockReturnValue(1200)
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  expect(onStop).not.toHaveBeenCalled()
  now.mockReturnValue(1600)
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  expect(onStop).toHaveBeenCalledTimes(1)
  now.mockRestore()
})

test('while only workers run, the button is Stop until you type, then Send', () => {
  // Condition: main is idle but workers run (workersRunning).
  // Expected: Stop with an empty box (it holds workers); typing turns it into Send, which sends.
  const onSend = vi.fn()
  const onStop = vi.fn()
  render(<Composer busy={false} workersRunning onSend={onSend} onStop={onStop} />)
  const stop = screen.getByRole('button', { name: 'Stop' })
  expect(stop).toHaveAttribute('title', 'Hold the running workers')
  const now = vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 1000)
  fireEvent.click(stop)
  now.mockRestore()
  expect(onStop).toHaveBeenCalledTimes(1)

  fireEvent.change(screen.getByRole('textbox', { name: 'Message' }), { target: { value: 'status?' } })
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  expect(onSend).toHaveBeenCalledWith('status?')
})

function attachable(upload: (file: File, onProgress: (f: number) => void) => Promise<Attachment>) {
  vi.spyOn(api, 'attachmentsSupported').mockResolvedValue(true)
  vi.spyOn(api, 'uploadAttachment').mockImplementation((_id, file, onProgress) => upload(file, onProgress))
}

test('attached files upload, block Send until ready, and end the message with an Attached list', async () => {
  let finish: (a: Attachment) => void = () => {}
  attachable((_file, onProgress) => {
    onProgress(0.4)
    return new Promise((resolve) => (finish = resolve))
  })
  const onSend = vi.fn()
  render(<Composer sessionId="s1" busy={false} onSend={onSend} onStop={vi.fn()} />)
  const input = await screen.findByLabelText('Files to attach')
  fireEvent.change(input, { target: { files: [new File(['x'], 'notes.md', { type: 'text/markdown' })] } })
  expect(await screen.findByText('Uploading 40%')).toBeInTheDocument()
  fireEvent.change(screen.getByRole('textbox', { name: 'Message' }), { target: { value: 'read this' } })
  expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
  await act(async () => finish({ path: '.tinycua/attachments/notes.md', name: 'notes.md', size: 1, content_type: 'text/markdown', is_image: false }))
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  expect(onSend).toHaveBeenCalledWith('read this\n\nAttached:\n- .tinycua/attachments/notes.md')
  expect(screen.queryByText('notes.md')).toBeNull()
})

test('removing a ready chip deletes its stored file; a failed delete still removes it with a note', async () => {
  attachable(() => Promise.resolve({ path: '.tinycua/attachments/a.txt', name: 'a.txt', size: 1, content_type: 'text/plain', is_image: false }))
  const remove = vi.spyOn(api, 'deleteAttachment').mockRejectedValue(new Error('boom'))
  render(<Composer sessionId="s1" busy={false} onSend={vi.fn()} onStop={vi.fn()} />)
  fireEvent.change(await screen.findByLabelText('Files to attach'), { target: { files: [new File(['x'], 'a.txt')] } })
  const chip = await screen.findByRole('button', { name: 'Remove a.txt' })
  fireEvent.click(chip)
  await waitFor(() => expect(remove).toHaveBeenCalledWith('s1', '.tinycua/attachments/a.txt'))
  expect(await screen.findByText('Removed from the message. The file stays in the session folder.')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Remove a.txt' })).toBeNull()
})

test('a rejected upload marks the chip failed with the reason and Retry', async () => {
  const { ApiError } = await import('../../api/client')
  attachable(() => Promise.reject(new ApiError(413, 'too_large', 'File is over 10 MB.')))
  render(<Composer sessionId="s1" busy={false} onSend={vi.fn()} onStop={vi.fn()} />)
  fireEvent.change(await screen.findByLabelText('Files to attach'), { target: { files: [new File(['x'], 'big.bin')] } })
  expect(await screen.findByText('File is over 10 MB.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Retry big.bin' })).toBeInTheDocument()
})

test('warns when an image is attached on a profile without vision', async () => {
  attachable(() => Promise.resolve({ path: '.tinycua/attachments/s.png', name: 's.png', size: 1, content_type: 'image/png', is_image: true }))
  render(
    <Composer sessionId="s1" busy={false} onSend={vi.fn()} onStop={vi.fn()} model={{ profiles: [profile('p1', 'Text only')], profileId: 'p1', onChange: vi.fn() }} />,
  )
  fireEvent.change(await screen.findByLabelText('Files to attach'), { target: { files: [new File(['x'], 's.png', { type: 'image/png' })] } })
  expect(await screen.findByText("This model can't view images; the agent gets the file path only.")).toBeInTheDocument()
})

test('hides the attach button with a reason on a server without uploads', async () => {
  vi.spyOn(api, 'attachmentsSupported').mockResolvedValue(false)
  render(<Composer sessionId="s1" busy={false} onSend={vi.fn()} onStop={vi.fn()} />)
  expect(await screen.findByText("This server can't receive files")).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Attach files' })).toBeNull()
})
