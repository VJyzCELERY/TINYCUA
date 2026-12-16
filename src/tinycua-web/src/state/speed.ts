/** Generation speed estimated in the browser from stream timing (FR-065). */

/** Streaming shorter than this gives no speed. */
const MIN_STREAM_SECONDS = 0.25

/** Output tokens per second between a call's first delta and its usage event; null when unknown. */
export function callTps(start: number | null, end: number, outputTokens: number): number | null {
  if (start === null || !(outputTokens > 0)) return null
  const seconds = end - start
  if (seconds < MIN_STREAM_SECONDS) return null
  return outputTokens / seconds
}

/** Mean speed over calls watched live; null when none were. */
export function averageTps(calls: { tps: number | null }[]): number | null {
  const known = calls.map((c) => c.tps).filter((t): t is number => t !== null)
  return known.length ? known.reduce((a, b) => a + b, 0) / known.length : null
}

/** "≈ 42 t/s", or "—" when unknown. */
export function formatTps(tps: number | null | undefined): string {
  return tps == null ? '—' : `≈ ${Math.round(tps)} t/s`
}
