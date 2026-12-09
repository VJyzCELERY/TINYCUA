/** A TinyCUA agent id: role plus 8 hex digits, e.g. `result_reviewer-a516681a`. */
export const AGENT_ID =
  /\b(?:main|information_digester|fact_finder|task_analyzer|task_assessor|task_executor|result_reviewer)-[0-9a-f]{8}\b/g

/** Matches a string that is exactly one agent id. */
export const WHOLE_AGENT_ID = new RegExp(`^${AGENT_ID.source}$`)

/** The 8-hex suffix that tells agents of one role apart. */
export function shortId(id: string): string {
  return id.slice(id.lastIndexOf('-') + 1)
}

/** The role part of an agent id. */
export function roleOf(id: string): string {
  return id.slice(0, id.lastIndexOf('-'))
}

/** Wrap bare agent ids in backticks (outside code) so Markdown renders them as chips. */
export function markAgentIds(text: string): string {
  return text
    .split(/(```[\s\S]*?(?:```|$))/)
    .map((part, i) =>
      i % 2 ? part : part.replace(new RegExp(`(\`[^\`]*\`)|${AGENT_ID.source}`, 'g'), (m, code) => code ?? `\`${m}\``),
    )
    .join('')
}
