function lineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'text-neutral-500'
  if (line.startsWith('+')) return 'bg-green-500/15 text-green-700 dark:text-green-300'
  if (line.startsWith('-')) return 'bg-red-500/15 text-red-700 dark:text-red-300'
  if (line.startsWith('@@')) return 'text-sky-600 dark:text-sky-400'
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
