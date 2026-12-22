"""Request bodies validated at the HTTP boundary."""

from __future__ import annotations

from typing import Annotated, Literal, Self
from urllib.parse import urlparse

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)
from tinycua.runtime.agents import DEFAULT_MAX_ITERATIONS
from tinycua.runtime.questions import MAX_QUESTIONS, MAX_TEXT
from tinycua.runtime.worker import DEFAULT_MAX_FIX_ROUNDS

DEFAULT_SETTINGS = {
    "max_parallel_llm": 1,
    "searxng_url": None,
    "allow_private_fetch": False,
    "retention_days": 7,
    "retention_max_gb": 2,
    "max_iterations": DEFAULT_MAX_ITERATIONS,
    "max_fix_rounds": DEFAULT_MAX_FIX_ROUNDS,
    "default_approval_mode": "ask",
}


def _http_url(value: str) -> str:
    """Accept only an absolute http(s) URL."""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("must be an http(s) URL")
    return value


HttpUrlText = Annotated[str, AfterValidator(_http_url)]


class SettingsUpdate(BaseModel):
    """Any subset of the runtime settings."""

    max_parallel_llm: int = Field(default=None, ge=1, le=16)
    searxng_url: HttpUrlText | None = None
    allow_private_fetch: StrictBool = None  # type: ignore[assignment]
    retention_days: float = Field(default=None, gt=0)
    retention_max_gb: float = Field(default=None, gt=0)
    max_iterations: StrictInt = Field(default=None, ge=0)  # 0 = no limit
    max_fix_rounds: StrictInt = Field(default=None, ge=0)  # 0 = no limit
    default_approval_mode: Literal["ask", "yolo"] = None  # type: ignore[assignment]


class ProfileIn(BaseModel):
    """A model profile (OpenAI-compatible endpoint)."""

    name: str = Field(min_length=1)
    base_url: HttpUrlText
    model: str = Field(min_length=1)
    api_key: str | None = None
    supports_vision: StrictBool = False
    max_context: int = Field(default=131072, gt=0)


class FolderCreate(BaseModel):
    """A folder to make: one ``name`` directly inside the absolute ``parent``."""

    parent: str
    name: str


class SessionCreate(BaseModel):
    """New-session fields; all optional."""

    title: str | None = None
    workdir: str | None = None
    model_profile_id: str | None = None
    approval_mode: Literal["ask", "yolo"] | None = None  # None = the default setting


class SessionPatch(BaseModel):
    """Updatable session fields (``workdir`` is accepted only unchanged)."""

    title: str = Field(default=None, min_length=1)
    workdir: str | None = None
    model_profile_id: str | None = None
    approval_mode: Literal["ask", "yolo"] = None  # type: ignore[assignment]


class MessageIn(BaseModel):
    """A user chat message."""

    text: str = Field(min_length=1)


class RewindIn(BaseModel):
    """Resend from one of the user's messages: rewind to before it, send ``text``."""

    seq: int = Field(ge=0)
    text: str = Field(min_length=1)


class ControlIn(BaseModel):
    """A user control action on one agent."""

    action: Literal["pause", "resume", "cancel"]
    message: str | None = None


class DecideIn(BaseModel):
    """A decision on a pending approval."""

    approve: StrictBool


class AnswerItem(BaseModel):
    """The answer to one question: options (each may have a note), own text."""

    model_config = {"extra": "forbid"}

    choices: list[StrictInt] | None = None
    notes: dict[int, str] | None = None
    text: str | None = Field(default=None, max_length=MAX_TEXT)


class AnswerIn(BaseModel):
    """The outcome of a pending ``ask_user`` call; give exactly one field.

    ``answers`` has one item per question, in order; ``reply`` is one free
    chat reply to the whole call; ``declined`` skips the call.
    """

    model_config = {"extra": "forbid"}

    answers: list[AnswerItem] | None = Field(
        default=None, min_length=1, max_length=MAX_QUESTIONS
    )
    reply: str | None = Field(default=None, max_length=MAX_TEXT)
    declined: Literal[True] | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        given = [v for v in (self.answers, self.reply, self.declined) if v is not None]
        if len(given) != 1:
            raise ValueError("give exactly one of answers, reply or declined")
        return self
