import { useState } from 'react'

/** Ghost "Copy" button that copies text and confirms for a moment (FR-064). */
export function CopyButton({ text, label = 'Copy', className = '' }: { text: string; label?: string; className?: string }) {
  const [copied, setCopied] = useState(false)

  function copy() {
    navigator.clipboard?.writeText(text).then(
      () => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      },
      () => {},
    )
  }

  return (
    <button type="button" className={`btn btn-ghost btn-xs px-1.5 font-normal text-muted ${className}`} aria-label={label} onClick={copy}>
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}
