/** Token count as "27.5k", or the plain number under 1,000. */
export function formatTokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1).replace(/\.0$/, '')}k` : String(n)
}

interface Props {
  /** Latest context size in tokens, or null when no usage was reported. */
  used: number | null | undefined
  /** Context window in tokens, or null when unknown. */
  window: number | null | undefined
}

const TRACK = 'relative h-2 w-16 shrink-0 rounded-xs border border-edge'

/** Fixed-length context budget bar: near full from 80%, over with a notch (style.md §6.7). */
export function ContextBar({ used, window }: Props) {
  if (used == null || window == null || window <= 0) {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-muted" aria-label="Context: no token usage reported" title="No token usage reported yet">
        <span className={TRACK} />
        <span>~%</span>
      </span>
    )
  }
  const pct = Math.round((used / window) * 100)
  const exact = `Context: ${formatTokens(used)} / ${formatTokens(window)} tokens, ${pct}%`
  const over = used > window
  const near = !over && pct >= 80
  const name = over ? `${exact}, over by ${formatTokens(used - window)} tokens` : near ? `${exact}, near full` : exact
  return (
    <span className="inline-flex items-center gap-1.5 text-xs" tabIndex={0} title={exact.slice(9)} aria-label={name}>
      <span className={TRACK}>
        <span
          data-part="fill"
          className={`absolute inset-y-0 left-0 ${over || near ? 'bg-warn' : 'bg-ink/60'}`}
          style={{ width: `${over ? 100 : pct}%` }}
        />
        {over && <span data-part="notch" className="absolute -inset-y-[3px] -right-[3px] w-[3px] bg-danger" />}
      </span>
      <span className={over || near ? 'font-semibold text-warn' : 'text-muted'}>
        {over ? `Over by ${formatTokens(used - window)}` : near ? 'Near full' : `${pct}%`}
      </span>
    </span>
  )
}
