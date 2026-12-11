import { render, screen } from '@testing-library/react'
import { describe, expect, test } from 'vitest'
import { ContextBar } from './ContextBar'

describe('ContextBar', () => {
  test('below 80% shows the percentage', () => {
    // Condition: 9.8k of a 32,768-token window.
    // Expected: "30%", with the exact values as its accessible name.
    render(<ContextBar used={9800} window={32768} />)
    const bar = screen.getByLabelText('Context: 9.8k / 32.8k tokens, 30%')
    expect(bar).toHaveTextContent('30%')
    expect(bar).toHaveAttribute('tabindex', '0')
  })

  test('from 80% it says "Near full" and fills proportionally', () => {
    const { container } = render(<ContextBar used={27500} window={32768} />)
    const bar = screen.getByLabelText('Context: 27.5k / 32.8k tokens, 84%, near full')
    expect(bar).toHaveTextContent('Near full')
    expect(container.querySelector('[data-part="fill"]')).toHaveStyle({ width: '84%' })
  })

  test('over the window it is full and says by how much', () => {
    const { container } = render(<ContextBar used={34100} window={32768} />)
    const bar = screen.getByLabelText('Context: 34.1k / 32.8k tokens, 104%, over by 1.3k tokens')
    expect(bar).toHaveTextContent('Over by 1.3k')
    expect(container.querySelector('[data-part="fill"]')).toHaveStyle({ width: '100%' })
    expect(container.querySelector('[data-part="notch"]')).toBeInTheDocument()
  })

  test.each([
    [null, 32768],
    [1200, null],
    [1200, 0],
  ])('used %s of window %s is unknown', (used, window) => {
    // Condition: no usage reported, or no usable window.
    // Expected: an empty track labelled "Unknown".
    const { container } = render(<ContextBar used={used} window={window} />)
    expect(screen.getByLabelText('Context: no token usage reported')).toHaveTextContent('Unknown')
    expect(container.querySelector('[data-part="fill"]')).not.toBeInTheDocument()
  })
})
