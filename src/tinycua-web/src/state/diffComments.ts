/** Diff-line comments sent as steering (FR-029). */

const HUNK = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/

/** File line number of each diff line: new side for added and context lines, old side for removed; null for headers. */
export function diffLineNumbers(diff: string): (number | null)[] {
  let oldLine = 0
  let newLine = 0
  let inHunk = false
  return diff.split('\n').map((line) => {
    const hunk = HUNK.exec(line)
    if (line.startsWith('diff ')) {
      inHunk = false
      return null
    }
    if (hunk) {
      oldLine = Number(hunk[1])
      newLine = Number(hunk[2])
      inHunk = true
      return null
    }
    if (!inHunk || line.startsWith('---') || line.startsWith('+++') || line.startsWith('\\')) return null
    if (line.startsWith('-')) return oldLine++
    if (line.startsWith('+')) return newLine++
    oldLine++
    return newLine++
  })
}

/** The message an agent receives: where, which code, then the comment. */
export function commentQuote(path: string, line: number, code: string, comment: string): string {
  return `Comment on ${path} line ${line}:\n> ${code}\n\n${comment.trim()}`
}
