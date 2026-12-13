import { expect, test } from 'vitest'
import { commentQuote, diffLineNumbers } from './diffComments'

test('numbers diff lines from hunk headers: new side for added and context, old side for removed', () => {
  // Condition: a unified diff with headers, one hunk starting at old 10 / new 12.
  // Expected: headers have no number; context 12, removed old 11, added 13, context 14.
  const diff = ['--- a/x.py', '+++ b/x.py', '@@ -10,3 +12,3 @@', ' keep', '-old', '+new', ' tail'].join('\n')
  expect(diffLineNumbers(diff)).toEqual([null, null, null, 12, 11, 13, 14])
})

test('quotes the path, line and code before the comment', () => {
  expect(commentQuote('src/a.py', 13, '+new', 'Use a constant here')).toBe(
    'Comment on src/a.py line 13:\n> +new\n\nUse a constant here',
  )
})
