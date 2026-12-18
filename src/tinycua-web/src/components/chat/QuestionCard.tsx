import { useState, type FormEvent } from 'react'
import { api, errorMessage } from '../../api/client'
import type { AskedQuestion, PendingQuestion, QuestionAnswer } from '../../api/types'

interface Props {
  question: PendingQuestion
  agentLabel: string
  /** The answer was accepted; the asking agent goes on with it. */
  onAnswered: (callId: string) => void
}

interface Draft {
  choices: number[]
  text: string
}

const emptyDraft = (): Draft => ({ choices: [], text: '' })

function toAnswer(draft: Draft): QuestionAnswer {
  const text = draft.text.trim()
  return { choices: draft.choices.length ? [...draft.choices].sort((a, b) => a - b) : null, text: text || null }
}

const answered = (draft: Draft) => draft.choices.length > 0 || draft.text.trim() !== ''

/** Card for an agent's `ask_user` call: options per question, free text, one submit. */
export function QuestionCard({ question, agentLabel, onAnswered }: Props) {
  const [drafts, setDrafts] = useState<Draft[]>(() => question.questions.map(emptyDraft))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ready = drafts.every(answered)
  const base = `question-${question.call_id}`

  function update(index: number, change: (draft: Draft) => Draft) {
    setDrafts((list) => list.map((d, i) => (i === index ? change(d) : d)))
  }

  function choose(index: number, q: AskedQuestion, option: number, checked: boolean) {
    update(index, (d) => {
      if (!q.multi_select) return { ...d, choices: checked ? [option] : [] }
      const rest = d.choices.filter((c) => c !== option)
      return { ...d, choices: checked ? [...rest, option] : rest }
    })
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!ready || busy) return
    setBusy(true)
    setError(null)
    try {
      await api.answerQuestion(question.call_id, drafts.map(toAnswer))
      onAnswered(question.call_id)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      aria-label={`Question from ${agentLabel}`}
      data-pending-question={question.call_id}
      tabIndex={-1}
      className="card my-3 scroll-mt-4 border-2 border-action p-4 text-sm focus:outline-2 focus:outline-offset-2 focus:outline-action"
    >
      <p className="mb-2 font-semibold">Needs you · {agentLabel} asks</p>
      <form onSubmit={submit} className="space-y-4">
        {question.questions.map((q, index) => {
          const legendId = `${base}-q${index}`
          const textId = `${base}-text${index}`
          const options = q.options.map((option, n) => {
            const optionId = `${base}-q${index}-o${n}`
            const descriptionId = option.description ? `${optionId}-d` : undefined
            return (
              <label key={optionId} htmlFor={optionId} className="flex items-start gap-2">
                <input
                  id={optionId}
                  type={q.multi_select ? 'checkbox' : 'radio'}
                  name={q.multi_select ? optionId : legendId}
                  className="mt-0.5"
                  checked={drafts[index].choices.includes(n)}
                  onChange={(e) => choose(index, q, n, e.target.checked)}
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
            )
          })
          return (
            <fieldset key={legendId} className="space-y-1.5">
              <legend id={legendId} className="mb-1 font-medium">
                {q.question}
              </legend>
              {q.multi_select ? (
                <div className="space-y-1">
                  <p className="text-xs text-muted">Choose any that apply.</p>
                  {options}
                </div>
              ) : (
                <div role="radiogroup" aria-labelledby={legendId} className="space-y-1">
                  {options}
                </div>
              )}
              <label className="sr-only" htmlFor={textId}>
                Your own answer, or a note, for: {q.question}
              </label>
              <input
                id={textId}
                className="input min-h-8 w-full py-1"
                placeholder="Your own answer, or a note"
                value={drafts[index].text}
                onChange={(e) => update(index, (d) => ({ ...d, text: e.target.value }))}
              />
            </fieldset>
          )
        })}
        <div className="flex items-center gap-2">
          <button type="submit" className="btn btn-primary" disabled={!ready || busy}>
            Send answer
          </button>
          {!ready && <span className="text-xs text-muted">Answer every question to send.</span>}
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
