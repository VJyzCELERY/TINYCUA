function lineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'text-muted'
  if (line.startsWith('+')) return 'bg-add/12 text-ink'
  if (line.startsWith('-')) return 'bg-danger/10 text-ink'
  if (line.startsWith('@@')) return 'text-muted'
  return ''
}

/** Unified diff with added/removed lines coloured. */
export function DiffView({ diff }: { diff: string }) {
  return (
    <pre className="code-block" aria-label="Diff">
      {diff.split('\n').map((line, i) => (
        <div key={i} className={lineClass(line)}>
          {line || ' '}
        </div>
      ))}
    </pre>
  )
}

/** Pretty-print a value as JSON (strings are shown as-is). */
export function JsonBlock({ value }: { value: unknown }) {
  const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2)
  return <pre className="code-block">{text}</pre>
}
