"""Serialize SDK messages to JSON for storage and back, plus search text."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel
from tinycua_sdk import ContentPart


def _default(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return str(value)


def dump_message(message: dict[str, Any]) -> str:
    """Encode a message dict (ContentParts included) as JSON."""
    return json.dumps(message, default=_default)


def load_message(raw: str) -> dict[str, Any]:
    """Decode a stored message, restoring file parts as ``ContentPart``."""
    message = json.loads(raw)
    content = message.get("content")
    if isinstance(content, list):
        message["content"] = [
            ContentPart.model_validate(p)
            if isinstance(p, dict) and p.get("type") == "file"
            else p
            for p in content
        ]
    return message


def message_text(message: dict[str, Any]) -> str:
    """Flatten a message into searchable text (content, tool calls, reasoning)."""
    parts: list[str] = []
    content = message.get("content")
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for part in content:
            text = (
                part.get("text")
                if isinstance(part, dict)
                else getattr(part, "text", None)
            )
            if text:
                parts.append(text)
    for call in message.get("tool_calls") or []:
        function = call.get("function", {})
        parts.append(f"{function.get('name', '')} {function.get('arguments', '')}")
    if message.get("reasoning_content"):
        parts.append(message["reasoning_content"])
    return "\n".join(parts)
