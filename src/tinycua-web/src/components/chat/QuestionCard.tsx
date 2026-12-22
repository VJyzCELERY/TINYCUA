import { useState, type FormEvent, type KeyboardEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AskedQuestion, PendingQuestion, QuestionAnswer, QuestionOutcome } from '../../api/types'

interface Props {
  question: PendingQuestion
  agentLabel: string
  /** The outcome was accepted; the asking agent goes on with it. */
  onAnswered: (callId: string) => void
}

interface Draft {
  choices: number[]
  /** Note text per option; an entry (even blank) means its field is open. */
  notes: Record<number, string>
  /** The user's own answer is picked, like one more option. */
  own: boolean
  text: string
}

const emptyDraft = (): Draft => ({ choices: [], notes: {}, own: false, text: '' })

/** Only what is picked is sent: notes of unpicked options and an unpicked own answer stay drafts. */
function toAnswer(draft: Draft): QuestionAnswer {
  const choices = [...draft.choices].sort((a, b) => a - b)
  const notes = Object.fromEntries(choices.map((n) => [n, draft.notes[n]?.trim()]).filter(([, note]) => note))
  return { choices, notes, text: draft.own ? draft.text.trim() : null }
}

const answered = (draft: Draft) => (draft.own ? draft.text.trim() !== '' : draft.choices.length > 0)

function pick(draft: Draft, q: AskedQuestion, option: number, checked: boolean): Draft {
  if (!q.multi_select) return { ...draft, choices: checked ? [option] : [], own: false }
  const rest = draft.choices.filter((c) => c !== option)
  return { ...draft, choices: checked ? [...rest, option] : rest }
}

function pickOwn(draft: Draft, q: AskedQuestion, own: boolean): Draft {
  return { ...draft, own, choices: own && !q.multi_select ? [] : draft.choices }
}

interface FieldProps {
  id: string
  q: AskedQuestion
  draft: Draft
  onChange: (change: (draft: Draft) => Draft) => void
}

/** One question: its options, each with an optional note, and the user's own answer as the last option. */
function QuestionField({ id, q, draft, onChange }: FieldProps) {
  const legendId = `${id}-legend`
  const type = q.multi_select ? 'checkbox' : 'radio'
  const options = q.options.map((option, n) => {
    const optionId = `${id}-o${n}`
    const descriptionId = option.description ? `${optionId}-d` : undefined
    const checked = draft.choices.includes(n)
    const noteOpen = checked && draft.notes[n] !== undefined
    return (
      <div key={optionId}>
        <div className="flex items-start gap-x-3 @max-xs:flex-wrap">
          <label htmlFor={optionId} className="flex items-start gap-2">
            <input
              id={optionId}
              type={type}
              name={id}
              className="mt-0.5"
              checked={checked}
              onChange={(e) => onChange((d) => pick(d, q, n, e.target.checked))}
              aria-describedby={descriptionId}
            />
            <span>
              <span>{option.label}</span>
              {option.description && (
                <span id={descriptionId} className="block text-xs text-muted">
                  {option.description}
                </span>
              )}
            </span>
          </label>
          {!noteOpen && (
            <button
              type="button"
              className="shrink-0 text-xs leading-5 text-action underline @max-xs:ml-5"
              aria-label={`Add note for ${option.label}`}
              onClick={() =>
                onChange((d) => ({ ...pick(d, q, n, true), notes: { ...d.notes, [n]: d.notes[n] ?? '' } }))
              }
            >
              Add note
            </button>
          )}
        </div>
        {noteOpen && (
          <input
            autoFocus
            className="input mt-1 ml-5 min-h-8 w-[calc(100%-1.25rem)] py-1"
            aria-label={`Note for ${option.label}`}
            placeholder={`Note for ${option.label}`}
            value={draft.notes[n]}
            onChange={(e) => onChange((d) => ({ ...d, notes: { ...d.notes, [n]: e.target.value } }))}
          />
        )}
      </div>
    )
  })
  const own = (
    <div className="flex items-center gap-2">
      <input
        type={type}
        name={id}
        checked={draft.own}
        onChange={(e) => onChange((d) => pickOwn(d, q, e.target.checked))}
        aria-label={`Your own answer for: ${q.question}`}
      />
      <input
        className="input min-h-8 w-full py-1"
        aria-label={`Your own answer text for: ${q.question}`}
        placeholder="Your own answer"
        value={draft.text}
        onChange={(e) => onChange((d) => ({ ...pickOwn(d, q, e.target.value.trim() !== ''), text: e.target.value }))}
      />
    </div>
  )
  return (
    <fieldset className="space-y-1.5">
      <legend id={legendId} className="mb-1 font-medium">
        {q.question}
      </legend>
      {q.multi_select && <p className="text-xs text-muted">Choose any that apply.</p>}
      <div role={q.multi_select ? undefined : 'radiogroup'} aria-labelledby={q.multi_select ? undefined : legendId} className="space-y-1.5">
        {options}
        {own}
      </div>
    </fieldset>
  )
}

/**
 * Card for an agent's `ask_user` call. The user answers each question, skips the call, or
 * replies in their own words in the card's chat box, which goes to the agent that asked.
 */
export function QuestionCard({ question, agentLabel, onAnswered }: Props) {
  const [drafts, setDrafts] = useState<Draft[]>(() => question.questions.map(emptyDraft))
  const [chatting, setChatting] = useState(false)
  const [reply, setReply] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ready = chatting ? reply.trim() !== '' : drafts.every(answered)

  async function send(outcome: QuestionOutcome) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await api.answerQuestion(question.call_id, outcome)
      onAnswered(question.call_id)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent | KeyboardEvent) {
    event.preventDefault()
    if (ready) void send(chatting ? { reply: reply.trim() } : { answers: drafts.map(toAnswer) })
  }

  return (
    <section
      aria-label={`Question from ${agentLabel}`}
      data-pending-question={question.call_id}
      tabIndex={-1}
      className="card my-3 scroll-mt-4 border-2 border-action p-4 text-sm focus:outline-2 focus:outline-offset-2 focus:outline-action"
    >
      <p className="mb-2 font-semibold">Needs you · {agentLabel} asks</p>
      <form onSubmit={submit} className="@container space-y-4">
        {chatting ? (
          <>
            <ul className="space-y-1 font-medium">
              {question.questions.map((q, index) => (
                <li key={index}>{q.question}</li>
              ))}
            </ul>
            <textarea
              autoFocus
              rows={3}
              className="input w-full"
              aria-label={`Reply to ${agentLabel}`}
              placeholder={`Reply to ${agentLabel}`}
              value={reply}
              onChange={(e) => setReply(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e)
              }}
            />
          </>
        ) : (
          question.questions.map((q, index) => (
            <QuestionField
              key={index}
              id={`question-${question.call_id}-q${index}`}
              q={q}
              draft={drafts[index]}
              onChange={(change) => setDrafts((list) => list.map((d, i) => (i === index ? change(d) : d)))}
            />
          ))
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" className="btn btn-primary" disabled={!ready || busy}>
            {chatting ? 'Send reply' : 'Send answer'}
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => setChatting(!chatting)}>
            {chatting ? 'Back to options' : 'Answer in chat'}
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={busy}
            title="Decline to answer; the agent goes on without it"
            onClick={() => void send({ declined: true })}
          >
            Skip
          </button>
          {!ready && !chatting && <span className="text-xs text-muted">Answer every question to send.</span>}
        </div>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-danger">
          {error}
        </p>
      )}
    </section>
  )
}
