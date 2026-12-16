import { render, screen } from '@testing-library/react'
import { describe, expect, test } from 'vitest'
import { StatusMark } from './StatusMark'

describe('StatusMark', () => {
  test.each([
    ['pending', 'Pending', 'ring'],
    ['running', 'Running', 'half'],
    ['in_progress', 'In progress', 'half'],
    ['awaiting_approval', 'Needs you', 'disc'],
    ['paused', 'Paused', 'bar'],
    ['done', 'Done', 'disc'],
    ['approved', 'Approved', 'disc'],
    ['failed', 'Failed', 'cross'],
    ['denied', 'Denied', 'cross'],
    ['cancelled', 'Cancelled', 'strike'],
    ['skipped', 'Skipped', 'strike'],
    ['interrupted', 'Interrupted', 'broken'],
  ])('%s shows the label "%s" with the %s mark', (status, label, mark) => {
    // Condition: a known status.
    // Expected: its style-guide label is visible and the mark is decorative.
    const { container } = render(<StatusMark status={status} />)
    expect(screen.getByText(label)).toBeVisible()
    const svg = container.querySelector('svg')
    expect(svg).toHaveAttribute('aria-hidden', 'true')
    expect(svg).toHaveAttribute('data-mark', mark)
  })

  test('colours carry meaning only alongside the label', () => {
    // Condition: needs-you, failed and interrupted marks.
    // Expected: action, danger and warn tokens respectively.
    const { container, rerender } = render(<StatusMark status="awaiting_approval" />)
    expect(container.firstElementChild).toHaveClass('text-action')
    rerender(<StatusMark status="failed" />)
    expect(container.firstElementChild).toHaveClass('text-danger')
    rerender(<StatusMark status="interrupted" />)
    expect(container.firstElementChild).toHaveClass('text-warn')
  })

  test('a held paused agent reads "Held"', () => {
    render(<StatusMark status="paused" hold />)
    expect(screen.getByText('Held')).toBeInTheDocument()
    expect(screen.queryByText('Paused')).not.toBeInTheDocument()
  })

  test('an unknown status falls back to a hairline ring and its raw text', () => {
    const { container } = render(<StatusMark status="warming_up" />)
    expect(screen.getByText('warming up')).toBeInTheDocument()
    expect(container.querySelector('svg')).toHaveAttribute('data-mark', 'ring')
  })

  test('a hidden label stays in the accessible text', () => {
    render(<StatusMark status="running" hideLabel />)
    expect(screen.getByText('Running')).toHaveClass('sr-only')
  })
})
