"""``tinycua``: a thin command-line client of the TinyCUA HTTP API.

It talks only HTTP (httpx) and never imports the runtime, so scripts can
drive a running ``tinycua-server``.

Example:
    $ tinycua sessions create --title demo
    $ tinycua send <session-id> "Create hello.txt" --wait
    $ tinycua export <session-id> --format jsonl -o trace.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

DEFAULT_URL = "http://127.0.0.1:48765"
_TERMINAL = frozenset({"done", "failed", "cancelled"})


class CliError(Exception):
    """A failure reported to the user as ``error: <message>``."""


async def _call(client: httpx.AsyncClient, method: str, path: str, **kw: Any) -> Any:
    """Send one request; return the decoded JSON (or text) body.

    Raises:
        CliError: On an API error response.
    """
    response = await client.request(method, path, **kw)
    if response.is_error:
        raise CliError(_error_message(response))
    if "json" in response.headers.get("content-type", ""):
        return response.json()
    return response.text


def _error_message(response: httpx.Response) -> str:
    try:
        return response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {response.status_code}"


def _print_json(value: Any) -> None:
    print(json.dumps(value, indent=2))


def _tree_lines(agents: list[dict[str, Any]]) -> list[str]:
    """Render agents as an indented tree using ``parent_id``."""
    children: dict[str | None, list[dict[str, Any]]] = {}
    ids = {a["id"] for a in agents}
    for agent in agents:
        parent = agent["parent_id"] if agent["parent_id"] in ids else None
        children.setdefault(parent, []).append(agent)
    lines: list[str] = []

    def walk(parent: str | None, depth: int) -> None:
        for a in children.get(parent, []):
            held = ", held" if a["hold"] else ""
            lines.append(
                f"{'  ' * depth}- {a['role']} {a['id']} [{a['status']}{held}]"
                f" {a['title']}"
            )
            walk(a["id"], depth + 1)

    walk(None, 0)
    return lines


# --- send -------------------------------------------------------------------


async def _sse_events(lines: AsyncIterator[str]) -> AsyncIterator[dict[str, Any]]:
    """Parse SSE lines into event dicts (comments skipped)."""
    data: list[str] = []
    async for line in lines:
        if line.startswith("data:"):
            data.append(line[5:].strip())
        elif not line and data:
            yield json.loads("\n".join(data))
            data = []


class _Follower:
    """Print the main agent's content deltas and all tool calls of one turn."""

    def __init__(self, main_id: str | None, start: float) -> None:
        self.main_id, self.start, self.running = main_id, start, False

    def handle(self, event: dict[str, Any]) -> bool:
        """Print what ``event`` shows; return whether the main turn ended."""
        if event["created_at"] < self.start:
            return False
        kind, aid, payload = event["type"], event["agent_run_id"], event["payload"]
        if kind == "agent.created" and payload.get("role") == "main":
            self.main_id = aid
        elif kind == "tool.started":
            call = payload.get("call", {})
            print(f"\n[{aid}] {call.get('name')}({call.get('arguments', '')})")
        elif aid == self.main_id and kind == "llm.delta":
            if payload.get("kind") == "content":
                print(payload["delta"], end="", flush=True)
        elif aid == self.main_id and kind == "agent.status":
            self.running = self.running or payload["status"] == "running"
            return self.running and payload["status"] in _TERMINAL
        return False


async def _follow(lines: AsyncIterator[str], follower: _Follower) -> None:
    async for event in _sse_events(lines):
        if follower.handle(event):
            return


async def _main_id(client: httpx.AsyncClient, session: str) -> str | None:
    agents = await _call(client, "GET", f"/api/sessions/{session}/agents")
    return next((a["id"] for a in agents if a["role"] == "main"), None)


async def _send_stream(client: httpx.AsyncClient, args: argparse.Namespace) -> int:
    """Stream one main turn's content and tool calls from SSE as it runs."""
    url = f"/api/sessions/{args.session}/events"
    async with client.stream("GET", url, timeout=None) as response:
        if response.is_error:
            await response.aread()
            raise CliError(_error_message(response))
        lines = response.aiter_lines()
        await anext(lines)  # ": connected" — the server is subscribed
        follower = _Follower(await _main_id(client, args.session), time.time())
        post = asyncio.create_task(
            _call(
                client,
                "POST",
                f"/api/sessions/{args.session}/messages",
                json={"text": args.text},
                timeout=None,
            )
        )
        follow = asyncio.create_task(_follow(lines, follower))
        await asyncio.wait({post, follow}, return_when=asyncio.FIRST_COMPLETED)
        if post.done() and post.exception():
            follow.cancel()
        else:
            await follow
        await post
    print()
    return 0


async def _send(client: httpx.AsyncClient, args: argparse.Namespace) -> int:
    if args.stream:
        return await _send_stream(client, args)
    params = {"wait": "true", "timeout": args.timeout} if args.wait else {}
    timeout = args.timeout + 60 if args.wait else None
    body = await _call(
        client,
        "POST",
        f"/api/sessions/{args.session}/messages",
        params=params,
        json={"text": args.text},
        timeout=timeout,
    )
    print(body["reply"] or "")
    if args.wait:
        print(f"\nstatus: {body['status']}")
        print("\n".join(_tree_lines(body["agents"])))
    return 0


# --- other commands ---------------------------------------------------------


def _setting_value(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text


async def _settings(client: httpx.AsyncClient, args: argparse.Namespace) -> int:
    if not args.set:
        _print_json(await _call(client, "GET", "/api/settings"))
        return 0
    pairs = [item.partition("=") for item in args.set]
    if any(not sep or not key for key, sep, _ in pairs):
        print("error: --set expects key=value", file=sys.stderr)
        return 2
    body = {key: _setting_value(value) for key, _, value in pairs}
    _print_json(await _call(client, "PUT", "/api/settings", json=body))
    return 0


async def _export(client: httpx.AsyncClient, args: argparse.Namespace) -> int:
    response = await client.get(
        f"/api/sessions/{args.session}/export", params={"format": args.format}
    )
    if response.is_error:
        raise CliError(_error_message(response))
    if args.output:
        Path(args.output).write_text(response.text)
    else:
        print(response.text)
    return 0


def _json_command(
    method: str, path: str, body: Callable | None
) -> Callable[[httpx.AsyncClient, argparse.Namespace], Awaitable[int]]:
    """Build a handler that sends one request and prints the JSON result.

    Args:
        method: HTTP method.
        path: Path template filled from the parsed arguments.
        body: Builds the JSON body from the arguments, if any.
    """

    async def handler(client: httpx.AsyncClient, args: argparse.Namespace) -> int:
        kw = {"json": body(args)} if body else {}
        _print_json(await _call(client, method, path.format(**vars(args)), **kw))
        return 0

    return handler


def _drop_none(**fields: Any) -> dict[str, Any]:
    return {k: v for k, v in fields.items() if v is not None}


_HANDLERS: dict[str, Callable[[httpx.AsyncClient, argparse.Namespace], Any]] = {
    "sessions.create": _json_command(
        "POST",
        "/api/sessions",
        lambda a: _drop_none(
            title=a.title,
            workdir=a.workdir,
            approval_mode=a.mode,
            model_profile_id=a.profile,
        ),
    ),
    "sessions.list": _json_command("GET", "/api/sessions", None),
    "profiles.add": _json_command(
        "POST",
        "/api/model-profiles",
        lambda a: _drop_none(
            name=a.name,
            base_url=a.base_url,
            model=a.model,
            api_key=a.api_key,
            supports_vision=a.supports_vision,
            max_context=a.max_context,
        ),
    ),
    "profiles.list": _json_command("GET", "/api/model-profiles", None),
    "agents": _json_command("GET", "/api/sessions/{session}/agents", None),
    "control": _json_command(
        "POST",
        "/api/agents/{agent}/control",
        lambda a: _drop_none(action=a.verb, message=a.message),
    ),
    "approve": _json_command(
        "POST",
        "/api/approvals/{approval}/decide",
        lambda a: {"approve": not a.deny},
    ),
    "send": _send,
    "export": _export,
    "settings": _settings,
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tinycua", description="TinyCUA API client")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"default: {DEFAULT_URL}")
    sub = parser.add_subparsers(dest="command", required=True)

    sessions = sub.add_parser("sessions").add_subparsers(dest="action", required=True)
    create = sessions.add_parser("create")
    create.add_argument("--title")
    create.add_argument("--workdir")
    create.add_argument("--mode", choices=["ask", "yolo"])
    create.add_argument("--profile", help="model profile id")
    sessions.add_parser("list")

    send = sub.add_parser("send", help="send a message to a session")
    send.add_argument("session")
    send.add_argument("text")
    send.add_argument("--wait", action="store_true", help="wait for workers")
    send.add_argument("--timeout", type=float, default=1800)
    send.add_argument("--stream", action="store_true", help="stream the reply")

    sub.add_parser("agents").add_argument("session")
    control = sub.add_parser("control")
    control.add_argument("agent")
    control.add_argument(
        "verb", metavar="action", choices=["pause", "resume", "cancel"]
    )
    control.add_argument("--message")

    approve = sub.add_parser("approve")
    approve.add_argument("approval")
    approve.add_argument("--deny", action="store_true")

    export = sub.add_parser("export")
    export.add_argument("session")
    export.add_argument("--format", choices=["json", "jsonl"], default="json")
    export.add_argument("-o", "--output")

    profiles = sub.add_parser("profiles").add_subparsers(dest="action", required=True)
    add = profiles.add_parser("add")
    add.add_argument("--name", required=True)
    add.add_argument("--base-url", required=True)
    add.add_argument("--model", required=True)
    add.add_argument("--api-key")
    add.add_argument("--supports-vision", action="store_true")
    add.add_argument("--max-context", type=int, help="tokens (default 131072)")
    profiles.add_parser("list")

    sub.add_parser("settings").add_argument("--set", action="append", default=[])
    return parser


async def _run(args: argparse.Namespace) -> int:
    key = f"{args.command}.{args.action}" if "action" in args else args.command
    async with httpx.AsyncClient(base_url=args.url, timeout=60) as client:
        return await _HANDLERS[key](client, args)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Arguments (default ``sys.argv[1:]``).

    Returns:
        Exit code: 0 on success, 1 on API or connection errors, 2 on usage.
    """
    args = _parser().parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except CliError as exc:
        print(f"error: {exc}", file=sys.stderr)
    except httpx.TransportError:
        print(f"error: cannot reach {args.url}", file=sys.stderr)
    return 1
