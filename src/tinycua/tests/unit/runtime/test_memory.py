"""Tests for the recall/pin/mark tools (tinycua/runtime/memory.py)."""

import json

import pytest

from tinycua.runtime.compaction import Compactor
from tinycua.runtime.memory import memory_tools

HISTORY = [
    {"role": "user", "content": "Build the YAML parser for config files"},
    {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "c1",
                "type": "function",
                "function": {"name": "read", "arguments": '{"path": "cfg.py"}'},
            }
        ],
    },
    {"role": "tool_result", "call_id": "c1", "content": "def load(): pass"},
    {"role": "assistant", "content": "The loader is a stub; tokenizer needed."},
    {"role": "user", "content": "Also support TOML please"},
]


@pytest.fixture
async def agent(runtime):
    aid = await runtime["host"].create(runtime["session"]["id"], "task_executor")
    for seq, message in enumerate(HISTORY):
        await runtime["host"].append_message(aid, seq, message)
    tools = {t.name: t for t in memory_tools(runtime["db"], aid)}
    return {"id": aid, "tools": tools, **runtime}


async def test_recall_query_ranks_matching_messages(agent):
    """Condition: keyword query. Expected: matching #N lines, best first."""
    out = await agent["tools"]["recall"].invoke(query="TOML")
    assert out.splitlines() == ["#4 user: Also support TOML please"]


async def test_recall_query_tolerates_fts_syntax(agent):
    """Condition: query with quotes and operators. Expected: no error."""
    out = await agent["tools"]["recall"].invoke(query='"stub" AND (tokenizer')
    assert out.startswith("#3 assistant:")


async def test_recall_regex_and_no_match(agent):
    """Condition: regex query; then a query with no hits; then a bad regex.
    Expected: regex hit; 'no matches'; readable error."""
    tools = agent["tools"]
    assert (await tools["recall"].invoke(query=r"T[O]ML", regex=True)).startswith("#4")
    assert await tools["recall"].invoke(query="kubernetes") == "no matches"
    assert "invalid regex" in await tools["recall"].invoke(query="(", regex=True)


async def test_recall_ref_returns_full_message_with_tool_calls(agent):
    """Condition: ref to an assistant tool-call message. Expected: full JSON."""
    out = await agent["tools"]["recall"].invoke(ref=1)
    assert out.startswith("#1 assistant:")
    assert json.loads(out.split("\n", 1)[1])["tool_calls"][0]["id"] == "c1"


async def test_recall_range_lists_lines_and_reports_missing_ref(agent):
    """Condition: #2-#3 range; then an unknown ref. Expected: two lines; error."""
    out = await agent["tools"]["recall"].invoke(from_seq=2, to_seq=3)
    assert out.splitlines() == [
        "#2 tool_result: def load(): pass",
        "#3 assistant: The loader is a stub; tokenizer needed.",
    ]
    assert await agent["tools"]["recall"].invoke(ref=99) == "no message #99"


async def test_recall_is_scoped_to_the_calling_agent(agent):
    """Condition: another agent recalls the same keyword. Expected: no matches."""
    other = await agent["host"].create(agent["session"]["id"], "task_analyzer")
    tools = {t.name: t for t in memory_tools(agent["db"], other)}
    assert await tools["recall"].invoke(query="TOML") == "no matches"


async def test_recall_requires_one_mode(agent):
    """Condition: no arguments. Expected: usage error."""
    assert "give one of" in await agent["tools"]["recall"].invoke()


async def test_pin_sets_replaces_and_removes_shown_in_summary(agent):
    """Condition: pin, replace, then remove. Expected: summary shows latest;
    removal drops it; bad key rejected."""
    pin = agent["tools"]["pin"]
    assert await pin.invoke(key="style", text="use tabs") == "pinned style"
    assert await pin.invoke(key="style", text="use spaces") == "pinned style"
    rows = await agent["db"].fetch_all(
        "SELECT key, text, source FROM pins WHERE scope_id = ?", (agent["id"],)
    )
    assert rows == [{"key": "style", "text": "use spaces", "source": "agent"}]
    assert await pin.invoke(key="style", remove=True) == "removed pin style"
    assert "invalid pin key" in await pin.invoke(key="bad key!", text="x")
    assert "text is required" in await pin.invoke(key="k")


async def test_mark_open_close_and_range_create_notes(agent):
    """Condition: open a tag, close it with a note; mark a past range.
    Expected: notes with seq ranges; recall(note=..) and recall(tag=..)."""
    mark, recall = agent["tools"]["mark"], agent["tools"]["recall"]
    assert await mark.invoke(open="parser") == "opened parser at #5"
    await agent["host"].append_message(agent["id"], 5, {"role": "user", "content": "x"})
    closed = await mark.invoke(close="parser", title="Parser", note="YAML done")
    assert closed == "closed parser: note n1 #5-#5"
    assert await mark.invoke(from_seq=0, to_seq=3, tag="setup", title="Setup") == (
        "note n2 #0-#3"
    )
    assert "Parser" in await recall.invoke(note="n1")
    assert "YAML done" in await recall.invoke(note="n1")
    assert await recall.invoke(tag="setup") == "n2 #0-#3 Setup"
    assert "no open mark" in await mark.invoke(close="nothing")


async def test_marks_appear_in_compaction_summary(agent):
    """Condition: a closed note exists and history is compacted.
    Expected: summary lists the note id."""
    await agent["tools"]["mark"].invoke(
        from_seq=0, to_seq=3, tag="setup", title="Setup"
    )
    compactor = Compactor(agent["db"], max_context=lambda _aid: 40)
    view = await compactor.view(
        agent["id"], [{"role": "system", "content": "s"}, *HISTORY]
    )
    assert "note n1 [setup] #0-#3 Setup" in view[1]["content"]
