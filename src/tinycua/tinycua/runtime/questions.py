"""Questions a planning agent asks the user with the ``ask_user`` tool.

A question is not a separate record: it is an ``ask_user`` tool call whose
result stays pending until the user answers, replies in their own words or
declines. The ``before_tool`` guard
(:meth:`Questions.intercept`) validates the call, keeps it in memory under its
tool call id, announces ``question.asked``, sets the agent ``pending`` and
waits. The answer becomes that call's tool result, so it reaches only the
agent that asked. Nothing is stored beyond the transcript and the event log;
a restart forgets pending calls and ``AgentHost.recover`` marks their agents
interrupted.

Example:
    >>> spec = AgentSpec("task_analyzer", prompt, [ask_user_tool(), ...],
    ...                  before_tool=guard)  # guard calls questions.intercept
    >>> await questions.answer("call_1", [{"choices": [0], "notes": {0: "v2"}}])
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any

from tinycua_sdk import Tool

from tinycua.runtime.agents import AgentHost

MAX_QUESTIONS = 4
MIN_OPTIONS, MAX_OPTIONS = 2, 4
MAX_QUESTION, MAX_LABEL, MAX_DESCRIPTION, MAX_TEXT = 500, 80, 200, 4000

_OPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "description": f"Short choice (≤ {MAX_LABEL})."},
        "description": {
            "type": "string",
            "description": f"What the choice means (≤ {MAX_DESCRIPTION}).",
        },
    },
    "required": ["label"],
}
_QUESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {
            "type": "string",
            "description": f"The question, one clear sentence (≤ {MAX_QUESTION}).",
        },
        "multi_select": {
            "type": "boolean",
            "description": "True when several options may be chosen together.",
        },
        "options": {
            "type": "array",
            "items": _OPTION_SCHEMA,
            "description": f"{MIN_OPTIONS} to {MAX_OPTIONS} distinct choices.",
        },
    },
    "required": ["question", "options"],
}
ASK_USER_DESCRIPTION = (
    "Ask the user 1 to 4 multiple-choice questions and wait for the answer."
    " Use it only for a real ambiguity that changes the plan. The user may pick"
    " options (with a note on each), write their own answer, reply in chat, or"
    " decline to answer; the outcome is this call's result."
)
DECLINED = (
    "The user declined to answer. Do not ask this again: go on with your best"
    " judgment and state the assumption you made."
)
CHAT_REPLY = "The user answered in chat instead of choosing options:"


def ask_user_tool() -> Tool:
    """Return the ``ask_user`` tool (schema only; the guard answers it)."""

    async def ask_user(questions: list) -> str:  # noqa: ARG001 - schema only
        return "error: ask_user is handled by the runtime and is unavailable here"

    return Tool(
        name="ask_user",
        description=ASK_USER_DESCRIPTION,
        parameters={
            "type": "object",
            "properties": {
                "questions": {
                    "type": "array",
                    "items": _QUESTION_SCHEMA,
                    "description": f"1 to {MAX_QUESTIONS} questions.",
                }
            },
            "required": ["questions"],
        },
        _callable=ask_user,
    )


class AnswerError(ValueError):
    """An answer that does not fit its questions (safe to show)."""


@dataclass
class _Pending:
    session_id: str
    agent_run_id: str
    questions: list[dict[str, Any]]
    future: asyncio.Future[str]
    created_at: float = field(default_factory=time.time)


class Questions:
    """Pending ``ask_user`` calls of one runtime, keyed by tool call id."""

    def __init__(self, host: AgentHost | None) -> None:
        """Bind to the host that announces events and sets statuses."""
        self.host = host
        self._pending: dict[str, _Pending] = {}

    async def intercept(
        self, session_id: str, agent_id: str, call: dict[str, Any]
    ) -> str | None:
        """Answer an ``ask_user`` call from the user; ignore other tools.

        Args:
            session_id: Session of the asking agent.
            agent_id: The asking agent run.
            call: The SDK tool call ``{id, name, arguments}``.

        Returns:
            ``None`` for other tools; otherwise the answer text, or an
            ``error: ...`` result for an invalid call.
        """
        if call.get("name") != "ask_user":
            return None
        try:
            questions = _questions(call.get("arguments") or {})
        except ValueError as exc:
            return f"error: {exc}"
        call_id = str(call.get("id") or "")
        if not call_id or call_id in self._pending:
            return "error: this ask_user call id is already pending"
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._pending[call_id] = _Pending(session_id, agent_id, questions, future)
        try:
            await self._publish(
                call_id, "question.asked", {"call_id": call_id, "questions": questions}
            )
            await self.host.set_status(agent_id, "pending")
            text = await future
        except asyncio.CancelledError:
            # Cancelled before an answer: announce it so the card closes.
            if call_id in self._pending:
                await self._publish(
                    call_id,
                    "question.answered",
                    {"call_id": call_id, "status": "cancelled"},
                )
            raise
        finally:
            self._pending.pop(call_id, None)
        await self.host.set_status(agent_id, "running")
        return text

    async def answer(self, call_id: str, answers: Any) -> bool:
        """Answer a pending call: one ``{choices?, notes?, text?}`` per question.

        ``notes`` maps a chosen option's index to the user's note on it, and
        ``text`` is the user's own answer. On a single-select question the own
        answer takes the place of an option.

        Returns:
            ``False`` when the call is not pending (unknown, answered or
            cancelled).

        Raises:
            AnswerError: The answers do not fit the questions; the call stays
                pending.
        """
        pending = self._pending.get(call_id)
        if pending is None or pending.future.done():
            return False
        try:
            clean = _answers(pending.questions, answers)
        except ValueError as exc:
            raise AnswerError(str(exc)) from None
        result = _format(pending.questions, clean)
        return await self._settle(call_id, "answered", result, answers=clean)

    async def answer_text(self, call_id: str, text: str) -> bool:
        """Answer a whole pending call with one chat reply.

        Returns:
            ``False`` when the call is not pending.

        Raises:
            AnswerError: The reply is blank or too long; the call stays pending.
        """
        if call_id not in self._pending:
            return False
        try:
            reply = _text(text, "reply", MAX_TEXT)
        except ValueError as exc:
            raise AnswerError(str(exc)) from None
        result = f"{CHAT_REPLY}\n{reply}"
        return await self._settle(call_id, "answered", result, reply=reply)

    async def decline(self, call_id: str) -> bool:
        """Tell the asking agent that the user will not answer; it goes on.

        Returns:
            ``False`` when the call is not pending.
        """
        return await self._settle(call_id, "declined", DECLINED)

    async def _settle(
        self, call_id: str, status: str, result: str, **details: Any
    ) -> bool:
        """End a pending call with ``result`` and announce it."""
        pending = self._pending.get(call_id)
        if pending is None or pending.future.done():
            return False
        self._pending.pop(call_id)
        await self._publish_for(
            pending,
            "question.answered",
            {"call_id": call_id, "status": status, **details},
        )
        pending.future.set_result(result)
        return True

    def pending_for(self, agent_run_id: str) -> str | None:
        """Return the call id ``agent_run_id`` waits on, or ``None``."""
        for call_id, pending in self._pending.items():
            if pending.agent_run_id == agent_run_id:
                return call_id
        return None

    def list(self, session_id: str) -> list[dict[str, Any]]:
        """List a session's pending calls, oldest first."""
        rows = [
            {
                "call_id": call_id,
                "agent_run_id": p.agent_run_id,
                "questions": p.questions,
                "created_at": p.created_at,
            }
            for call_id, p in self._pending.items()
            if p.session_id == session_id
        ]
        return sorted(rows, key=lambda r: r["created_at"])

    async def _publish(self, call_id: str, kind: str, payload: dict) -> None:
        await self._publish_for(self._pending[call_id], kind, payload)

    async def _publish_for(self, pending: _Pending, kind: str, payload: dict) -> None:
        await self.host.bus.publish(
            pending.session_id, kind, payload, agent_run_id=pending.agent_run_id
        )


def _text(value: Any, name: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"each {name} must be non-blank text")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"each {name} must be at most {limit} characters")
    return value


def _option(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError("each option must be an object with a label")
    option = {"label": _text(raw.get("label"), "label", MAX_LABEL)}
    description = raw.get("description")
    if description is not None and str(description).strip():
        option["description"] = _text(description, "description", MAX_DESCRIPTION)
    return option


def _question(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("each question must be an object")
    multi = raw.get("multi_select", False)
    if not isinstance(multi, bool):
        raise ValueError("multi_select must be true or false")
    options = raw.get("options")
    if not isinstance(options, list) or not (
        MIN_OPTIONS <= len(options) <= MAX_OPTIONS
    ):
        raise ValueError(f"each question needs {MIN_OPTIONS} to {MAX_OPTIONS} options")
    clean = [_option(o) for o in options]
    labels = [o["label"] for o in clean]
    if len(set(labels)) != len(labels):
        raise ValueError("duplicate option label in one question")
    return {
        "question": _text(raw.get("question"), "question", MAX_QUESTION),
        "multi_select": multi,
        "options": clean,
    }


def _questions(arguments: dict[str, Any]) -> list[dict[str, Any]]:
    raw = arguments.get("questions")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = None
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_QUESTIONS:
        raise ValueError(f"ask_user takes 1 to {MAX_QUESTIONS} questions")
    return [_question(q) for q in raw]


def _choices(question: dict[str, Any], raw: Any) -> list[int]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("choices must be a list of option indexes")
    count = len(question["options"])
    if any(type(i) is not int or not 0 <= i < count for i in raw):
        raise ValueError(f"choices must be option indexes from 0 to {count - 1}")
    if len(set(raw)) != len(raw):
        raise ValueError("choices must not repeat an option")
    if len(raw) > 1 and not question["multi_select"]:
        raise ValueError("a single-select question takes at most one choice")
    return sorted(raw)


def _notes(choices: list[int], raw: Any) -> dict[int, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("notes must map option indexes to text")
    if any(type(i) is not int or i not in choices for i in raw):
        raise ValueError("a note needs its option to be chosen")
    if any(not isinstance(note, str) for note in raw.values()):
        raise ValueError("each note must be a string")
    return {i: _text(raw[i], "note", MAX_TEXT) for i in sorted(raw) if raw[i].strip()}


def _own_text(raw: Any) -> str | None:
    if raw is not None and not isinstance(raw, str):
        raise ValueError("text must be a string")
    text = (raw or "").strip()
    if len(text) > MAX_TEXT:
        raise ValueError(f"text must be at most {MAX_TEXT} characters")
    return text or None


def _answers(questions: list[dict[str, Any]], answers: Any) -> list[dict[str, Any]]:
    if not isinstance(answers, list) or len(answers) != len(questions):
        raise ValueError(f"give exactly {len(questions)} answer(s), one per question")
    clean = []
    for question, raw in zip(questions, answers, strict=True):
        if not isinstance(raw, dict):
            raise ValueError("each answer must be an object")
        choices = _choices(question, raw.get("choices"))
        text = _own_text(raw.get("text"))
        if not choices and not text:
            raise ValueError("every question needs a choice or text")
        if choices and text and not question["multi_select"]:
            raise ValueError(
                "a single-select question takes an option or your own answer, not both"
            )
        notes = _notes(choices, raw.get("notes"))
        clean.append({"choices": choices, "notes": notes, "text": text})
    return clean


def _format(questions: list[dict[str, Any]], answers: list[dict[str, Any]]) -> str:
    blocks = []
    for n, (question, answer) in enumerate(zip(questions, answers, strict=True), 1):
        notes, text = answer["notes"], answer["text"]
        parts = [
            question["options"][i]["label"]
            + (f" (note: {notes[i]})" if i in notes else "")
            for i in answer["choices"]
        ]
        if text:
            parts.append(f"own answer: {text}" if parts else text)
        blocks.append(f"Q{n}: {question['question']}\nA: {', '.join(parts)}")
    return "\n\n".join(blocks)
