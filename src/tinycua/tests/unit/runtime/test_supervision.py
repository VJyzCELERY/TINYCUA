"""Tests for natural completion and supervision tools (runtime/supervision.py)."""

import pytest
from tinycua_sdk import tool

from tinycua.runtime.agents import AgentSpec
from tinycua.runtime.supervision import supervision_tools


@tool
def echo(text: str) -> str:
    """Echo.

    Args:
        text: Text.
    """
    return text


def _user(text):
    return {"role": "user", "content": text}


async def _run(host, aid, spec, text):
    await host.start(aid, spec, [_user(text)])
    return await host.wait(aid)


@pytest.mark.parametrize(
    ("turns", "max_iterations", "reason"),
    [
        (
            [{"content": "looking", "tool_calls": [{"name": "echo", "arguments": {}}]}]
            * 2,
            50,
            "no_progress",
        ),
        (
            [{"content": "looking", "tool_calls": [{"name": "echo", "arguments": {}}]}],
            1,
            "max_iterations",
        ),
    ],
)
async def test_safety_stop_ends_failed_with_last_message(
    runtime, script, turns, max_iterations, reason
):
    """Condition: SDK stops the loop (repeat or iteration cap).

    Expected: status failed, last assistant message as result, reason as error.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_executor"] = turns
    aid = await host.create(sid, "task_executor")
    spec = AgentSpec("task_executor", "sys", [echo], max_iterations=max_iterations)
    assert await _run(host, aid, spec, "go") == "looking"
    row = await host.get(aid)
    assert (row["status"], row["error"]) == ("failed", reason)


async def test_natural_end_stores_final_message_as_done(runtime, script):
    """Condition: subagent loop ends with a plain answer.

    Expected: status done, final message as result.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_executor"] = [{"content": "all set"}]
    aid = await host.create(sid, "task_executor")
    assert await _run(host, aid, AgentSpec("task_executor", "sys"), "go") == "all set"
    row = await host.get(aid)
    assert (row["status"], row["result"], row["error"]) == ("done", "all set", None)


@pytest.fixture
async def tree(runtime, script):
    """Main → Information Digester worker → Task Executor, plus a stray agent."""
    host, sid = runtime["host"], runtime["session"]["id"]
    main = await host.create(sid, "main", title="Main")
    worker = await host.create(
        sid, "information_digester", parent_id=main, title="Worker"
    )
    task_executor = await host.create(
        sid, "task_executor", parent_id=worker, worker_id=worker, title="Build"
    )
    stray = await host.create(sid, "information_digester", title="Stray")
    script.turns["main"] = [{"content": "main done"}]
    script.turns["information_digester"] = [{"content": "worker done"}]
    script.turns["task_executor"] = [{"content": "wrote parser.py with TOML support"}]
    await _run(host, main, AgentSpec("main", "sys"), "hello main")
    await _run(
        host, worker, AgentSpec("information_digester", "sys"), "plan the parser"
    )
    await _run(
        host, task_executor, AgentSpec("task_executor", "sys"), "write the TOML parser"
    )
    await _run(
        host, stray, AgentSpec("information_digester", "sys"), "secret TOML plans"
    )
    specs = []

    def spec_for(agent_id):
        specs.append(agent_id)
        return AgentSpec("task_executor", "sys")

    return {
        "host": host,
        "sid": sid,
        "main": main,
        "worker": worker,
        "task_executor": task_executor,
        "stray": stray,
        "specs": specs,
        "spec_for": spec_for,
    }


def _tools(tree, scope, spec_for=None):
    tools = supervision_tools(
        tree["host"], tree["sid"], scope=scope, spec_for=spec_for or tree["spec_for"]
    )
    return {t.name: t for t in tools}


async def test_list_agents_session_scope_includes_every_agent(tree):
    """Condition: Information Digester scope (whole session).

    Expected: every agent incl. main, with role, status, title, parent, result.
    """
    out = await _tools(tree, None)["list_agents"].invoke()
    lines = out.splitlines()
    assert len(lines) == 4
    assert any(
        tree["task_executor"] in line
        and "task_executor" in line
        and "done" in line
        and "Build" in line
        and f"parent={tree['worker']}" in line
        and "wrote parser.py" in line
        for line in lines
    )
    assert any(tree["main"] in line for line in lines)


async def test_list_agents_agent_scope_shows_only_descendants(tree):
    """Condition: main agent scope.

    Expected: its worker and the worker's subagents; not main, not stray.
    """
    out = await _tools(tree, tree["main"])["list_agents"].invoke()
    assert tree["worker"] in out
    assert tree["task_executor"] in out
    assert tree["main"] not in out.replace(f"parent={tree['main']}", "")
    assert tree["stray"] not in out


async def test_read_transcript_returns_numbered_lines_in_range(tree):
    """Condition: in-scope agent, full and partial ranges.

    Expected: '#N role: text' lines; range respected.
    """
    read = _tools(tree, tree["main"])["read_transcript"]
    out = await read.invoke(agent_id=tree["task_executor"])
    assert out.splitlines() == [
        "#0 user: write the TOML parser",
        "#1 assistant: wrote parser.py with TOML support",
    ]
    assert await read.invoke(agent_id=tree["task_executor"], from_seq=1, to_seq=1) == (
        "#1 assistant: wrote parser.py with TOML support"
    )


@pytest.mark.parametrize("who", ["stray", "main", "missing"])
async def test_read_transcript_out_of_scope_is_refused(tree, who):
    """Condition: main-scope tools asked for a stray, itself, or unknown agent.

    Expected: an error text without transcript data.
    """
    agent_id = tree.get(who, "task_executor-nothere")
    out = await _tools(tree, tree["main"])["read_transcript"].invoke(agent_id=agent_id)
    assert out.startswith("error:")
    assert "#0" not in out


async def test_search_transcripts_ranks_hits_within_scope(tree):
    """Condition: keyword present in in-scope and out-of-scope transcripts.

    Expected: only in-scope hits, prefixed with agent id and #N.
    """
    search = _tools(tree, tree["main"])["search_transcripts"]
    out = await search.invoke(query="TOML")
    assert tree["stray"] not in out
    assert out.splitlines()[0].startswith(f"{tree['task_executor']} #")
    assert "secret" not in out


async def test_search_transcripts_filters_agent_ids_and_refuses_others(tree):
    """Condition: agent_ids filter, then an out-of-scope id, then no hits.

    Expected: filtered hits; error text; 'no matches'.
    """
    tools = _tools(tree, None)
    search = tools["search_transcripts"]
    out = await search.invoke(query="TOML", agent_ids=[tree["stray"]])
    assert out.splitlines() == [f"{tree['stray']} #0 user: secret TOML plans"]
    scoped = _tools(tree, tree["main"])["search_transcripts"]
    out = await scoped.invoke(query="TOML", agent_ids=[tree["stray"]])
    assert out.startswith("error:")
    assert await search.invoke(query="kubernetes") == "no matches"


async def test_ask_agent_resumes_finished_agent_and_returns_answer(tree, script):
    """Condition: ask a finished task_executor a question (sync spec_for).

    Expected: its answer; the question is appended to its own transcript.
    """
    script.turns["task_executor"] = [{"content": "I used tomllib"}]
    ask = _tools(tree, tree["main"])["ask_agent"]
    out = await ask.invoke(agent_id=tree["task_executor"], question="Which library?")
    assert out == "I used tomllib"
    assert tree["specs"] == [tree["task_executor"]]
    msgs = await tree["host"].messages(tree["task_executor"])
    assert [m["content"] for m in msgs[-2:]] == ["Which library?", "I used tomllib"]


async def test_ask_agent_accepts_async_spec_for(tree, script):
    """Condition: spec_for is a coroutine function.

    Expected: the agent still answers.
    """
    script.turns["information_digester"] = [{"content": "plan is ready"}]

    async def spec_for(_agent_id):
        return AgentSpec("information_digester", "sys")

    ask = _tools(tree, None, spec_for)["ask_agent"]
    assert await ask.invoke(agent_id=tree["stray"], question="?") == "plan is ready"


async def test_ask_agent_refuses_live_and_out_of_scope_agents(tree, script):
    """Condition: target is still running; then target is out of scope.

    Expected: error texts; the running agent is not restarted.
    """
    host = tree["host"]
    script.turns["task_executor"] = [{"content": "slow", "chunk_delay": 0.05}]
    await host.start(
        tree["task_executor"], AgentSpec("task_executor", "sys"), [_user("go")]
    )
    ask = _tools(tree, tree["main"])["ask_agent"]
    out = await ask.invoke(agent_id=tree["task_executor"], question="status?")
    assert out.startswith("error:")
    assert "read_transcript" in out
    await host.wait(tree["task_executor"])
    out = await ask.invoke(agent_id=tree["stray"], question="?")
    assert out.startswith("error:")
    assert tree["specs"] == []


async def test_ask_agent_refuses_the_main_agent(tree):
    """Condition: a session-scope supervisor asks the finished main agent.

    Expected: an error pointing to the transcript tools; main is not rebuilt
    and its transcript is unchanged.
    """
    host = tree["host"]
    before = await host.messages(tree["main"])
    ask = _tools(tree, None)["ask_agent"]

    out = await ask.invoke(agent_id=tree["main"], question="what did the user say?")

    assert out.startswith("error:")
    assert "read_transcript" in out
    assert "search_transcripts" in out
    assert tree["specs"] == []
    assert await host.messages(tree["main"]) == before
