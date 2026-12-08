import { isDiff } from '../../state/chat'
import { DiffView, JsonBlock } from '../DiffView'

interface Props {
  name: string
  arguments: unknown
  result?: string
}

/** Collapsible tool call with its arguments and (diff-aware) result. */
export function ToolCallView({ name, arguments: args, result }: Props) {
  return (
    <details className="card my-2 text-sm">
      <summary className="cursor-pointer px-3 py-2 font-mono">
        <span className="text-neutral-500">tool</span> {name}
        <span className="ml-2 text-xs text-neutral-500">{result === undefined ? 'running…' : 'done'}</span>
      </summary>
      <div className="space-y-2 px-3 pb-3">
        <div>
          <div className="label">Arguments</div>
          <JsonBlock value={args ?? {}} />
        </div>
        {result !== undefined && (
          <div>
            <div className="label">Result</div>
            {isDiff(result) ? <DiffView diff={result} /> : <JsonBlock value={result} />}
          </div>
        )}
      </div>
    </details>
  )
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
          <span className="text-neutral-500">tool</span> {name}
          <span className="ml-2 animate-pulse text-xs text-neutral-500">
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
