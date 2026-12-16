/** Approval ids decided in this browser for the page's lifetime (FR-048). */
const decided = new Set<string>()

export function rememberDecision(id: string): void {
  decided.add(id)
}

export function decidedHere(id: string): boolean {
  return decided.has(id)
}
