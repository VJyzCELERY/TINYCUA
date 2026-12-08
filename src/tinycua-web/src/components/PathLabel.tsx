import { useState } from 'react'

interface Props {
  /** Short kind of location, e.g. "workdir" or "sandbox". */
  label: string
  path: string
  className?: string
}

/** Compact monospace path (full path in the tooltip) with a copy button. */
export function PathLabel({ label, path, className = '' }: Props) {
  const [copied, setCopied] = useState(false)

  function copy() {
    navigator.clipboard?.writeText(path).then(
      () => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      },
      () => {},
    )
  }

  return (
    <div className={`flex min-w-0 items-center gap-1 font-mono text-xs text-neutral-500 ${className}`}>
      <span className="shrink-0">{label}:</span>
      <span className="min-w-0 truncate" title={path}>
        {path}
      </span>
      <button className="btn btn-ghost shrink-0 px-1 py-0 text-xs" onClick={copy} aria-label={`Copy ${label} path`} title="Copy path">
        {copied ? '✓' : '⧉'}
      </button>
    </div>
  )
}
