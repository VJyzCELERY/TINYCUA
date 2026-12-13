import { useState } from 'react'
import { api } from '../../api/client'
import { WHOLE_AGENT_ID } from '../../state/agentIds'
import { isCut, isDiff, textOf } from '../../state/chat'
import { usePref } from '../../state/prefs'
import { AgentChip } from '../AgentRef'
import { CopyButton } from '../CopyButton'
import { DiffView, JsonBlock } from '../DiffView'
import { StatusMark } from '../StatusMark'

/** The agent a tool call addresses (an ``agent_id`` or ``worker_id`` argument). */
function agentArgument(args: unknown): string | null {
  if (!args || typeof args !== 'object') return null
  const record = args as Record<string, unknown>
  const value = record.agent_id ?? record.worker_id
  return typeof value === 'string' && WHOLE_AGENT_ID.test(value) ? value : null
}

interface Props {
  name: string
  arguments: unknown
  result?: string
  /** Call id, to find the full result in the agent's stored messages. */
  callId?: string
  agentId?: string | null
  /** Shown from the live stream, where results are cut at the payload limit. */
  live?: boolean
}

const asText = (value: unknown) => (typeof value === 'string' ? value : JSON.stringify(value ?? {}, null, 2))

/** One-line tool call that expands to its arguments and (diff-aware) result. */
export function ToolCallView({ name, arguments: args, result, callId, agentId, live = false }: Props) {
  const [detail] = usePref('detail')
  const [full, setFull] = useState<string | null>(null)
  const target = agentArgument(args)
  const cut = live && isCut(result) && full === null
  const shown = full ?? result

  function onToggle(event: React.SyntheticEvent<HTMLDetailsElement>) {
    if (!event.currentTarget.open || !cut || !agentId || !callId) return
    api.agentMessages(agentId).then(
      (rows) => {
        const row = rows.find((m) => (m.tool_call_id ?? m.call_id) === callId)
        if (row) setFull(textOf(row.content))
      },
      () => {},
    )
  }

  return (
    <details key={detail} open={detail === 'verbose'} onToggle={onToggle} className="my-1.5 rounded-lg border border-rule text-sm">
      <summary className="flex cursor-pointer items-center gap-2 px-3 py-1.5 font-mono text-xs">
        <StatusMark status={result === undefined ? 'running' : 'done'} hideLabel />
        <span className="font-semibold text-ink">{name}</span>
        {target && <AgentChip id={target} />}
        <span className="min-w-0 flex-1 truncate text-muted">{preview(args)}</span>
        <span className="shrink-0 text-muted">{result === undefined ? 'running…' : 'done'}</span>
      </summary>
      <div className="space-y-2 px-3 pb-3">
        <div>
          <div className="flex items-center">
            <span className="label">Arguments</span>
            <CopyButton text={asText(args)} label={`Copy ${name} arguments`} className="ml-auto" />
          </div>
          <JsonBlock value={args ?? {}} />
        </div>
        {shown !== undefined && (
          <div>
            <div className="flex items-center">
              <span className="label">Result</span>
              <CopyButton text={shown} label={`Copy ${name} result`} className="ml-auto" />
            </div>
            {cut && <p className="mb-1 text-xs text-warn">Cut at 4,000 characters in the live view. The full result loads when the step is saved.</p>}
            {isDiff(shown) ? <DiffView diff={shown} /> : <JsonBlock value={shown} />}
          </div>
        )}
      </div>
    </details>
  )
}

/** Short one-line preview of tool arguments. */
function preview(args: unknown): string {
  if (!args || typeof args !== 'object') return typeof args === 'string' ? args.slice(0, 120) : ''
  const first = Object.values(args as Record<string, unknown>).find((v) => typeof v === 'string')
  return typeof first === 'string' ? first.split('\n')[0].slice(0, 120) : ''
}

/** Characters of streaming argument text shown; the rest is elided from the start. */
const DRAFT_TAIL = 2000

/** A tool call whose arguments are still streaming: name, size and the latest text. */
export function ToolDraftView({ name, args }: { name: string; args: string }) {
  const tail = args.length > DRAFT_TAIL ? `…${args.slice(-DRAFT_TAIL)}` : args
  return (
    <section className="card my-2 text-sm" aria-label={`tool ${name} writing arguments`} aria-busy="true">
      <details open>
        <summary className="cursor-pointer px-3 py-2 font-mono">
          <span className="text-muted">tool</span> {name}
          <span className="ml-2 animate-pulse text-xs text-muted">
            writing arguments… ({args.length} chars)
          </span>
        </summary>
        <div className="px-3 pb-3">
          <pre className="code-block">{tail}</pre>
        </div>
      </details>
    </section>
  )
}
