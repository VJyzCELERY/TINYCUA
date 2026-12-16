"""Web tools: ``fetch_url`` and ``web_search``.

``fetch_url`` downloads one page, converts HTML to markdown-ish text, and pages
the result by characters. Every hop (the first URL and each redirect) is
checked before it is requested: http(s) only, and the host must resolve to
public addresses unless private targets are allowed. ``web_search`` queries a
SearXNG endpoint. Both are closures built by :func:`web_tools`.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
from tinycua_sdk import Tool, tool

MAX_REDIRECTS = 5
MAX_SIZE = 5 * 1024 * 1024
TIMEOUT = 30
_TEXT_TYPES = ("text/", "application/json", "application/xml", "application/xhtml+xml")

Resolver = Callable[[str], list[str]]


class _HtmlToText(HTMLParser):
    """Convert HTML to markdown-ish text.

    Headings become ``#`` prefixes and links ``[text](href)``; ``script``,
    ``style`` and ``nav`` elements are dropped with their contents.
    """

    _SKIP = ("script", "style", "nav")
    _HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
    _BLOCK_END = ("p", "br", "li", "div", "tr")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._lines: list[str] = []
        self._text = ""
        self._skip = 0
        self._heading = 0
        self._link: list[str] | None = None
        self._href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Track skipped elements, headings and link starts."""
        if tag in self._SKIP:
            self._skip += 1
        elif self._skip:
            return
        elif tag in self._HEADINGS:
            self._flush()
            self._heading = int(tag[1])
        elif tag == "a":
            self._link = []
            self._href = next((v or "" for k, v in attrs if k == "href"), "")

    def handle_endtag(self, tag: str) -> None:
        """Close skipped elements, links, headings and blocks."""
        if tag in self._SKIP:
            self._skip = max(0, self._skip - 1)  # stray closing tags must not hide text
        elif self._skip:
            return
        elif tag == "a" and self._link is not None:
            text = " ".join(self._link)
            self._text += (f"[{text}]({self._href})" if self._href else text) + " "
            self._link = None
        elif tag in self._HEADINGS and self._heading:
            self._lines.append("#" * self._heading + " " + self._text.strip())
            self._text, self._heading = "", 0
        elif tag in self._BLOCK_END:
            self._flush()

    def handle_data(self, data: str) -> None:
        """Collect whitespace-normalized text outside skipped elements."""
        text = " ".join(data.split())
        if not text or self._skip:
            return
        if self._link is not None:
            self._link.append(text)
        else:
            self._text += text + " "

    def _flush(self) -> None:
        if self._text.strip():
            self._lines.append(self._text.strip())
        self._text = ""

    def render(self) -> str:
        """Return the collected lines joined by newlines."""
        self._flush()
        return "\n".join(self._lines)


def _system_resolve(host: str) -> list[str]:
    """Resolve ``host`` to IP strings; an empty list when it cannot resolve."""
    try:
        return [info[4][0] for info in socket.getaddrinfo(host, None)]
    except (socket.gaierror, UnicodeError):
        return []


def _is_public(ip: str) -> bool:
    address = ipaddress.ip_address(ip.split("%")[0])
    return address.is_global and not address.is_multicast


async def _check_url(url: str, allow_private: bool, resolve: Resolver) -> str | None:
    """Return why ``url`` may not be requested, or ``None`` when it may."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return f"unsupported scheme: {url}"
    host = parsed.hostname
    if not host:
        return f"missing host: {url}"
    if allow_private:
        return None
    # Note: the HTTP client resolves again, so DNS rebinding between this check
    # and the connection is not prevented; acceptable for a local single-user app.
    ips = await asyncio.to_thread(resolve, host)
    if not ips:
        return f"cannot resolve host: {host}"
    private = next((ip for ip in ips if not _is_public(ip)), None)
    return f"private host: {host} ({private})" if private else None


async def _read_capped(response: httpx.Response) -> bytes | None:
    """Read a streamed body; ``None`` once it exceeds ``MAX_SIZE``."""
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > MAX_SIZE:
            return None
    return bytes(body)


def _to_text(body: bytes, response: httpx.Response, content_type: str) -> str:
    """Decode the body and convert HTML to markdown-ish text."""
    text = body.decode(response.encoding or "utf-8", errors="replace")
    if content_type in ("text/html", "application/xhtml+xml"):
        parser = _HtmlToText()
        parser.feed(text)
        return parser.render()
    return text


async def _fetch_text(
    client: httpx.AsyncClient, url: str, allow_private: bool, resolve: Resolver
) -> dict:
    """Fetch ``url`` following checked redirects; return text or an error."""
    for _hop in range(MAX_REDIRECTS + 1):
        error = await _check_url(url, allow_private, resolve)
        if error:
            return {"error": error}
        async with client.stream("GET", url) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["location"])
                continue
            content_type = response.headers.get("content-type", "")
            content_type = content_type.split(";")[0].strip().lower()
            if not content_type.startswith(_TEXT_TYPES):
                return {"error": f"non-text content type: {content_type or 'none'}"}
            body = await _read_capped(response)
            if body is None:
                return {"error": f"response larger than {MAX_SIZE} bytes"}
            text = _to_text(body, response, content_type)
            return {"url": url, "status": response.status_code, "text": text}
    return {"error": f"too many redirects (more than {MAX_REDIRECTS})"}


def web_tools(
    searxng_url: str | None,
    allow_private: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
    resolve: Resolver = _system_resolve,
) -> list[Tool]:
    """Build the web tools for a session.

    Args:
        searxng_url: SearXNG base URL; ``web_search`` is included only when set.
        allow_private: Allow ``fetch_url`` to reach non-public addresses.
        transport: Optional httpx transport (``MockTransport`` in tests).
        resolve: Host-to-IPs resolver used for the private-address check.

    Returns:
        ``fetch_url``, plus ``web_search`` when ``searxng_url`` is set.
    """

    def client(**kwargs) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT, transport=transport, **kwargs)

    @tool(name="fetch_url")
    async def fetch_url(url: str, offset: int = 0, limit: int = 20000) -> dict:
        """Fetch a web page and return its text, paginated by characters.

        Only http(s) URLs to public hosts are allowed; HTML is converted to
        markdown-ish text and non-text content is refused.

        Args:
            url: The http(s) URL to fetch.
            offset: Zero-based character offset into the converted text.
            limit: Maximum characters to return.

        Returns:
            ``url`` (final, after redirects), ``status``, ``content``,
            ``total_chars`` and ``next_offset`` (``None`` at the end), or
            ``{"error": ...}``.
        """
        offset, limit = max(0, int(offset)), max(1, int(limit))
        try:
            async with client(follow_redirects=False) as http:
                result = await _fetch_text(http, url, allow_private, resolve)
        except httpx.HTTPError as exc:
            return {"error": f"HTTP error: {exc}"}
        if "error" in result:
            return result
        text = result.pop("text")
        end = offset + limit
        return {
            **result,
            "content": text[offset:end],
            "total_chars": len(text),
            "next_offset": end if end < len(text) else None,
        }

    if not searxng_url:
        return [fetch_url]
    search_url = f"{searxng_url.rstrip('/')}/search"

    @tool(name="web_search")
    async def web_search(query: str, max_results: int = 8) -> dict:
        """Search the web through the configured SearXNG instance.

        Args:
            query: The search query.
            max_results: Maximum results to return (1-20).

        Returns:
            ``{"results": [{"title", "url", "snippet"}, ...]}`` or
            ``{"error": ...}``.
        """
        count = max(1, min(int(max_results), 20))
        try:
            async with client(follow_redirects=True) as http:
                response = await http.get(
                    search_url, params={"q": query, "format": "json"}
                )
        except httpx.HTTPError as exc:
            return {"error": f"HTTP error: {exc}"}
        if response.status_code >= 400:
            return {"error": f"HTTP {response.status_code}"}
        try:
            items = response.json().get("results", [])
        except ValueError as exc:
            return {"error": f"invalid JSON: {exc}"}
        return {
            "results": [
                {
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "snippet": item.get("content", ""),
                }
                for item in items[:count]
            ]
        }

    return [fetch_url, web_search]
