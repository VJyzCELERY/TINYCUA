import json

import pytest

from tinycua.runtime.compaction import Compactor, estimate_tokens

SYSTEM = {"role": "system", "content": "sys"}


async def _agent(runtime):
    return await runtime["host"].create(runtime["session"]["id"], "task_executor")


def _history(turns: int, size: int = 400) -> list[dict]:
    msgs = [{"role": "user", "content": "Build the parser for config files"}]
    for i in range(turns):
        args = json.dumps({"path": f"src/f{i}.py"})
        msgs.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{i}",
                        "type": "function",
                        "function": {"name": "read", "arguments": args},
                    }
                ],
            }
        )
        body = {"error": "file not found"} if i == 1 else "x" * size
        msgs.append(
            {
                "role": "tool_result",
                "call_id": f"c{i}",
                "content": json.dumps(body) if i == 1 else body,
            }
        )
        msgs.append({"role": "assistant", "content": f"step {i} done " + "y" * size})
    return msgs


@pytest.fixture
def compactor(runtime):
    return Compactor(
        runtime["db"], max_context=lambda _aid: 2000, threshold=0.6, keep_ratio=0.3
    )


async def test_small_context_is_unchanged(runtime, compactor):
    """Condition: history under threshold. Expected: view equals input."""
    aid = await _agent(runtime)
    view = [SYSTEM, *_history(1, 10)]
    assert await compactor.view(aid, view) == view


async def test_large_context_compacts_with_safe_cut(runtime, compactor):
    """Condition: history over threshold. Expected: summary + tail under budget.

    The tail never starts with a tool result and a compaction row is stored.
    """
    aid = await _agent(runtime)
    view = await compactor.view(aid, [SYSTEM, *_history(8)])
    assert view[0] == SYSTEM
    assert view[1]["content"].startswith("<tinycua-summary>")
    assert view[2]["role"] in ("user", "assistant")
    assert estimate_tokens(view) <= 0.6 * 2000
    rows = await runtime["db"].fetch_all("SELECT upto_seq FROM compactions")
    assert len(rows) == 1


async def test_summary_lists_goal_files_errors_pins_and_refs(runtime):
    """Condition: compacted history with an error and a pin. Expected: sections."""
    compactor = Compactor(runtime["db"], max_context=lambda _aid: 6000)
    aid = await _agent(runtime)
    await compactor.pin(aid, "secrets", "Never print API keys", source="user")
    view = await compactor.view(aid, [SYSTEM, *_history(30)])
    summary = view[1]["content"]
    for expected in (
        "Never print API keys",
        "Build the parser",
        "- read: src/f",
        "[ERROR] read",
        "## Transcript",
        "recall",
    ):
        assert expected in summary


async def test_compaction_is_sticky_and_advances(runtime, compactor):
    """Condition: compacted once, then history grows. Expected: stable then moves."""
    aid = await _agent(runtime)
    history = _history(8)
    first = await compactor.view(aid, [SYSTEM, *history])
    again = await compactor.view(aid, [SYSTEM, *history])
    assert again == first
    grown = history + _history(8)[1:]
    await compactor.view(aid, [SYSTEM, *grown])
    rows = await runtime["db"].fetch_all("SELECT upto_seq FROM compactions ORDER BY id")
    assert len(rows) == 2
    assert rows[1]["upto_seq"] > rows[0]["upto_seq"]
