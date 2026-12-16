"""Tests for the web tools in tinycua/tools/web.py."""

import httpx
import pytest

from tinycua.tools import web
from tinycua.tools.web import web_tools

PUBLIC = {"example.com": "93.184.216.34", "other.org": "93.184.216.35"}
PRIVATE = {"intranet.local": "10.0.0.5", "localhost": "127.0.0.1"}


def _resolve(host: str) -> list[str]:
    """Fake DNS: known public and private names; unknown names fail."""
    return [{**PUBLIC, **PRIVATE}[host]] if host in {**PUBLIC, **PRIVATE} else []


def _tools(handler, *, searxng_url=None, allow_private=False):
    """Build web tools over a mock transport, recording every request."""
    seen: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return handler(request)

    tools = web_tools(
        searxng_url,
        allow_private=allow_private,
        transport=httpx.MockTransport(record),
        resolve=_resolve,
    )
    return {t.name: t for t in tools}, seen


def _html(request: httpx.Request) -> httpx.Response:
    body = (
        "<html><head><style>x{}</style><script>evil()</script></head><body>"
        "<nav>menu</nav><h1>Title</h1><p>Hello <a>bare</a> "
        "<a href='/next'>next</a></p></nav><p>after</p></body></html>"
    )
    return httpx.Response(200, html=body)


async def test_fetch_html_converts_to_text():
    """Condition: HTML page with script, nav, heading, links and a stray </nav>.
    Expected: markdown-ish text, scripts/nav dropped, later text kept."""
    tools, _ = _tools(_html)
    result = await tools["fetch_url"].invoke(url="https://example.com/")
    assert result["status"] == 200
    assert result["content"] == "# Title\nHello bare [next](/next)\nafter"
    assert result["next_offset"] is None


async def test_fetch_paginates_by_characters():
    """Condition: plain text longer than limit. Expected: page plus next_offset."""
    tools, _ = _tools(lambda r: httpx.Response(200, text="abcdefghij"))
    first = await tools["fetch_url"].invoke(url="https://example.com/a", limit=4)
    assert (first["content"], first["next_offset"], first["total_chars"]) == (
        "abcd",
        4,
        10,
    )
    last = await tools["fetch_url"].invoke(
        url="https://example.com/a", offset=8, limit=4
    )
    assert (last["content"], last["next_offset"]) == ("ij", None)


@pytest.mark.parametrize(
    ("url", "error"),
    [
        ("ftp://example.com/x", "unsupported scheme"),
        ("https:///nohost", "missing host"),
        ("http://intranet.local/admin", "private host"),
        ("http://localhost:9091/", "private host"),
        ("http://nowhere.invalid/", "cannot resolve"),
    ],
)
async def test_fetch_rejects_bad_targets_before_any_request(url, error):
    """Condition: bad scheme, no host, private or unresolvable host.
    Expected: error and the transport is never called."""
    tools, seen = _tools(_html)
    result = await tools["fetch_url"].invoke(url=url)
    assert error in result["error"]
    assert seen == []


async def test_fetch_allows_private_when_enabled():
    """Condition: allow_private=True. Expected: private host is fetched."""
    tools, seen = _tools(lambda r: httpx.Response(200, text="ok"), allow_private=True)
    result = await tools["fetch_url"].invoke(url="http://intranet.local/")
    assert result["content"] == "ok"
    assert seen == ["http://intranet.local/"]


async def test_fetch_blocks_redirect_to_private_host_before_following():
    """Condition: public page redirects to a private host.
    Expected: error; the private URL is never requested."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://intranet.local/x"})

    tools, seen = _tools(handler)
    result = await tools["fetch_url"].invoke(url="https://example.com/")
    assert "private host" in result["error"]
    assert seen == ["https://example.com/"]


async def test_fetch_follows_public_redirects_up_to_limit():
    """Condition: a relative redirect, then an endless redirect loop.
    Expected: the first resolves to the target; the loop stops at the limit."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(301, headers={"location": "https://other.org/end"})
        if request.url.path == "/end":
            return httpx.Response(200, text="done")
        return httpx.Response(302, headers={"location": "/loop"})

    tools, _ = _tools(handler)
    ok = await tools["fetch_url"].invoke(url="https://example.com/start")
    assert (ok["url"], ok["content"]) == ("https://other.org/end", "done")
    tools, seen = _tools(handler)
    looped = await tools["fetch_url"].invoke(url="https://example.com/loop")
    assert "too many redirects" in looped["error"]
    assert len(seen) == web.MAX_REDIRECTS + 1


async def test_fetch_refuses_non_text_and_oversized_bodies(monkeypatch):
    """Condition: image content type; text body over MAX_SIZE.
    Expected: content-type error; size error."""
    tools, _ = _tools(
        lambda r: httpx.Response(
            200, content=b"\x89PNG", headers={"content-type": "image/png"}
        )
    )
    assert (
        "non-text"
        in (await tools["fetch_url"].invoke(url="https://example.com/i"))["error"]
    )
    monkeypatch.setattr(web, "MAX_SIZE", 10)
    tools, _ = _tools(lambda r: httpx.Response(200, text="x" * 50))
    assert (
        "larger than"
        in (await tools["fetch_url"].invoke(url="https://example.com/big"))["error"]
    )


async def test_fetch_reports_transport_errors():
    """Condition: connection fails. Expected: error dict, no exception."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    tools, _ = _tools(handler)
    assert (
        "HTTP error"
        in (await tools["fetch_url"].invoke(url="https://example.com/"))["error"]
    )


async def test_search_only_exposed_with_searxng_url():
    """Condition: no SearXNG URL. Expected: only fetch_url."""
    tools, _ = _tools(_html)
    assert sorted(tools) == ["fetch_url"]


async def test_search_returns_capped_results():
    """Condition: SearXNG returns 3 results, max_results=2.
    Expected: two normalized results and the query forwarded as JSON search."""
    payload = {
        "results": [
            {"title": f"t{i}", "url": f"https://r/{i}", "content": f"s{i}"}
            for i in range(3)
        ]
    }

    tools, seen = _tools(
        lambda r: httpx.Response(200, json=payload), searxng_url="http://searx:8080/"
    )
    result = await tools["web_search"].invoke(query="tiny cua", max_results=2)
    assert result == {
        "results": [
            {"title": "t0", "url": "https://r/0", "snippet": "s0"},
            {"title": "t1", "url": "https://r/1", "snippet": "s1"},
        ]
    }
    assert seen == ["http://searx:8080/search?q=tiny+cua&format=json"]


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(503), "HTTP 503"),
        (httpx.Response(200, text="not json"), "invalid JSON"),
    ],
)
async def test_search_reports_upstream_errors(response, error):
    """Condition: SearXNG error status or non-JSON body. Expected: error dict."""
    tools, _ = _tools(lambda r: response, searxng_url="http://searx:8080")
    assert error in (await tools["web_search"].invoke(query="q"))["error"]
