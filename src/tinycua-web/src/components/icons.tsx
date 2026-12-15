import type { ReactNode } from 'react'

/** 16 px outline icon frame shared by the app chrome (style.md §6.7). */
function Icon({ size = 16, children }: { size?: number; children: ReactNode }) {
  return (
    <svg viewBox="0 0 16 16" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      {children}
    </svg>
  )
}

/** A window with a column on one side: the session rail (left) or the side panel (right). */
export function SidebarIcon({ side = 'left', open = false, size }: { side?: 'left' | 'right'; open?: boolean; size?: number }) {
  const x = side === 'left' ? 6 : 10
  return (
    <Icon size={size}>
      <rect x="1.75" y="2.75" width="12.5" height="10.5" rx="2" />
      {open && <rect x={side === 'left' ? 1.75 : x} y="2.75" width={side === 'left' ? x - 1.75 : 14.25 - x} height="10.5" rx="2" fill="currentColor" opacity="0.25" stroke="none" />}
      <path d={`M${x} 2.75v10.5`} />
    </Icon>
  )
}

/** New session: a square with a pencil writing out of its corner. */
export function ComposeIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <path d="M7.25 2.75h-2.5a2 2 0 0 0-2 2v6.5a2 2 0 0 0 2 2h6.5a2 2 0 0 0 2-2v-2.5" />
      <path d="M11.6 2.4a1.4 1.4 0 0 1 2 2L8.5 9.5l-2.75.75.75-2.75Z" />
    </Icon>
  )
}

export function FilterIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <path d="M2.25 3.25h11.5L9.5 8.5v4.25l-3-1.5V8.5z" />
    </Icon>
  )
}

export function MoreIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <circle cx="3.5" cy="8" r="0.6" fill="currentColor" />
      <circle cx="8" cy="8" r="0.6" fill="currentColor" />
      <circle cx="12.5" cy="8" r="0.6" fill="currentColor" />
    </Icon>
  )
}

export function SettingsIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <circle cx="8" cy="8" r="2" />
      <path d="M8 1.75v1.5M8 12.75v1.5M1.75 8h1.5M12.75 8h1.5M3.6 3.6l1.05 1.05M11.35 11.35l1.05 1.05M3.6 12.4l1.05-1.05M11.35 4.65l1.05-1.05" />
      <circle cx="8" cy="8" r="4.5" />
    </Icon>
  )
}

/** Send: an arrow pointing up. */
export function ArrowUpIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <path d="M8 13V3.5M3.75 7.5 8 3.25l4.25 4.25" />
    </Icon>
  )
}

/** Stop: a filled rounded square. */
export function StopIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <rect x="4.25" y="4.25" width="7.5" height="7.5" rx="1.5" fill="currentColor" stroke="none" />
    </Icon>
  )
}

/** A code file: angle brackets, for a changed file row. */
export function CodeIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <path d="M5.5 4.5 2 8l3.5 3.5M10.5 4.5 14 8l-3.5 3.5" />
    </Icon>
  )
}

/** Open elsewhere: an arrow leaving to the top right. */
export function ExternalIcon({ size }: { size?: number }) {
  return (
    <Icon size={size}>
      <path d="M5 11 11 5M6 5h5v5" />
    </Icon>
  )
}
