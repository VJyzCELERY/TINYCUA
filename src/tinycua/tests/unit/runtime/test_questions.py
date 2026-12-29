"""Tests for ask_user questions (tinycua/runtime/questions.py)."""

import asyncio

import pytest

from tinycua.runtime.agents import AgentSpec
from tinycua.runtime.questions import AnswerError, Questions, ask_user_tool

COLOR = {
    "question": "Which color?",
    "options": [{"label": "Red"}, {"label": "Blue", "description": "calm"}],
}
LONG = "x" * 201
LONG_OPTIONS = [{"label": "A"}, {"label": "B", "description": LONG}]
PARTS = {
    "question": "Which parts?",
    "multi_select": True,
    "options": [{"label": "API"}, {"label": "Web"}, {"label": "Docs"}],
}


def _ask(call_id, *questions):
    return {
        "tool_calls": [
            {
                "id": call_id,
                "name": "ask_user",
                "arguments": {"questions": list(questions)},
            }
        ]
    }


async def _start(runtime, script, questions, turn, *, role="task_analyzer"):
    """Start an agent whose first turn is ``turn`` and second answers."""
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue.setdefault(role, []).append([turn, {"content": "done"}])
    aid = await host.create(sid, role)

    async def before_tool(ctx, call):
        return await questions.intercept(sid, ctx.agent_id, call)

    spec = AgentSpec(role, "sys", [ask_user_tool()], before_tool=before_tool)
    await host.start(aid, spec, [{"role": "user", "content": "plan"}])
    return aid


async def _pending(questions, sid, count=1):
    """Wait until ``count`` ask_user calls are pending and return them."""
    for _ in range(300):
        rows = questions.list(sid)
        if len(rows) >= count:
            return rows
        await asyncio.sleep(0.01)
    raise AssertionError("no pending ask_user call")


async def _result(host, aid):
    results = [
        m["content"] for m in await host.messages(aid) if m["role"] == "tool_result"
    ]
    return results[-1]


async def _events(runtime, kind):
    rows = await runtime["db"].fetch_all(
        "SELECT payload_json FROM events WHERE type = ? ORDER BY seq", (kind,)
    )
    return [r["payload_json"] for r in rows]


@pytest.fixture
def questions(runtime):
    return Questions(runtime["host"])


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        (
            [{"choices": [1]}],
            "Q1: Which color?\nA: Blue",
        ),
        (
            [{"text": "  green  "}],
            "Q1: Which color?\nA: green",
        ),
        (
            [{"choices": [0], "notes": {0: " dark red "}}],
            "Q1: Which color?\nA: Red (note: dark red)",
        ),
        (
            [{"choices": [0], "notes": {0: "  "}}],
            "Q1: Which color?\nA: Red",
        ),
    ],
    ids=["option", "own-answer", "option-with-note", "blank-note"],
)
async def test_answer_becomes_tool_result_of_asking_call(
    runtime, script, questions, answers, expected
):
    """Condition: an agent asks one single-select question; the user answers.
    Expected: the agent waits as pending, the answer is its exact tool result,
    and its status returns to running before the run ends."""
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR))
    [row] = await _pending(questions, sid)
    assert (row["call_id"], row["agent_run_id"]) == ("c1", aid)
    assert row["questions"][0]["question"] == "Which color?"
    assert row["questions"][0]["multi_select"] is False
    assert (await host.get(aid))["status"] == "pending"
    assert questions.pending_for(aid) == "c1"

    assert await questions.answer("c1", answers) is True
    assert await host.wait(aid) == "done"
    assert await _result(host, aid) == expected
    assert questions.list(sid) == []
    assert questions.pending_for(aid) is None
    statuses = [p for p in await _events(runtime, "agent.status")]
    assert any('"running"' in s for s in statuses[-3:])
    assert len(await _events(runtime, "question.asked")) == 1
    [answered] = await _events(runtime, "question.answered")
    assert '"answered"' in answered


async def test_multi_select_answer_names_every_chosen_label(runtime, script, questions):
    """Condition: two questions, the second multi-select with two choices.
    Expected: labels in option order, each with its own note, then the user's
    own answer; one block per question."""
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR, PARTS))
    await _pending(questions, sid)
    answers = [
        {"choices": [0]},
        {"choices": [2, 0], "notes": {2: "short"}, "text": "CLI"},
    ]
    assert await questions.answer("c1", answers) is True
    assert await host.wait(aid) == "done"
    assert await _result(host, aid) == (
        "Q1: Which color?\nA: Red\n\n"
        "Q2: Which parts?\nA: API, Docs (note: short), own answer: CLI"
    )


@pytest.mark.parametrize(
    ("questions_arg", "reason"),
    [
        ([], "1 to 4 questions"),
        ([COLOR] * 5, "1 to 4 questions"),
        ([{**COLOR, "question": "  "}], "question"),
        ([{**COLOR, "options": [{"label": "Red"}]}], "2 to 4 options"),
        ([{**COLOR, "options": [{"label": str(i)} for i in range(5)]}], "options"),
        ([{**COLOR, "options": [{"label": "Red"}, {"label": " "}]}], "label"),
        ([{**COLOR, "options": [{"label": "Red"}, {"label": "Red"}]}], "duplicate"),
        ([{**COLOR, "question": "x" * 501}], "500"),
        ([{**COLOR, "options": [{"label": "Red"}, {"label": "x" * 81}]}], "80"),
        (
            [{**COLOR, "options": LONG_OPTIONS}],
            "200",
        ),
        ([{**COLOR, "multi_select": "maybe"}], "multi_select"),
        ("not a list", "1 to 4 questions"),
    ],
    ids=[
        "none",
        "too-many",
        "blank-question",
        "one-option",
        "five-options",
        "blank-label",
        "duplicate-label",
        "long-question",
        "long-label",
        "long-description",
        "bad-multi-select",
        "not-a-list",
    ],
)
async def test_invalid_call_returns_error_and_registers_nothing(
    runtime, script, questions, questions_arg, reason
):
    """Condition: ask_user with an invalid shape.
    Expected: an ``error:`` result naming the problem; nothing pending; the
    run goes on."""
    host, sid = runtime["host"], runtime["session"]["id"]
    turn = {
        "tool_calls": [
            {"id": "c1", "name": "ask_user", "arguments": {"questions": questions_arg}}
        ]
    }
    aid = await _start(runtime, script, questions, turn)
    assert await host.wait(aid) == "done"
    result = str(await _result(host, aid))
    assert result.startswith("error:")
    assert reason in result
    assert questions.list(sid) == []
    assert await _events(runtime, "question.asked") == []


async def test_questions_sent_as_json_string_are_accepted(runtime, script, questions):
    """Condition: the model sends ``questions`` as a JSON string.
    Expected: it is parsed and asked like a list."""
    sid = runtime["session"]["id"]
    turn = {
        "tool_calls": [
            {
                "id": "c1",
                "name": "ask_user",
                "arguments": {
                    "questions": '[{"question": "Q?", "options":'
                    ' [{"label": "a"}, {"label": "b"}]}]'
                },
            }
        ]
    }
    aid = await _start(runtime, script, questions, turn)
    [row] = await _pending(questions, sid)
    assert row["questions"][0]["options"][1]["label"] == "b"
    await questions.answer("c1", [{"choices": [0]}])
    await runtime["host"].wait(aid)


@pytest.mark.parametrize(
    "answers",
    [
        [],
        [{"choices": [0]}, {"choices": [0]}],
        [{}],
        [{"text": "   "}],
        [{"choices": []}],
        [{"choices": [2]}],
        [{"choices": [-1]}],
        [{"choices": [0, 1]}],
        [{"choices": [True]}],
        [{"choices": "0"}],
        [{"text": "x" * 4001}],
        [{"choices": [0], "text": "green"}],
        [{"choices": [0], "notes": {1: "not chosen"}}],
        [{"choices": [0], "notes": {0: "x" * 4001}}],
        [{"choices": [0], "notes": {0: 5}}],
        [{"choices": [0], "notes": ["note"]}],
        ["Red"],
        "Red",
    ],
    ids=[
        "no-answers",
        "too-many-answers",
        "empty",
        "blank-text",
        "no-choices-no-text",
        "out-of-range",
        "negative",
        "two-on-single-select",
        "bool-index",
        "choices-not-list",
        "long-text",
        "option-and-own-answer-on-single-select",
        "note-on-unchosen-option",
        "long-note",
        "note-not-text",
        "notes-not-object",
        "answer-not-object",
        "answers-not-list",
    ],
)
async def test_invalid_answer_raises_and_keeps_call_pending(
    runtime, script, questions, answers
):
    """Condition: an invalid answer to a single-select question.
    Expected: ValueError; the call stays pending and answerable."""
    sid = runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR))
    await _pending(questions, sid)
    with pytest.raises(ValueError):  # noqa: PT011 - reason varies per case
        await questions.answer("c1", answers)
    assert [r["call_id"] for r in questions.list(sid)] == ["c1"]
    assert await questions.answer("c1", [{"choices": [0]}]) is True
    await runtime["host"].wait(aid)


async def test_repeated_choice_on_multi_select_is_rejected(runtime, script, questions):
    """Condition: a multi-select answer repeats an option index.
    Expected: ValueError; the call stays pending."""
    sid = runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", PARTS))
    await _pending(questions, sid)
    with pytest.raises(ValueError, match="repeat"):
        await questions.answer("c1", [{"choices": [1, 1]}])
    assert await questions.answer("c1", [{"choices": [1, 2]}]) is True
    await runtime["host"].wait(aid)


async def test_answer_unknown_or_settled_call_returns_false(runtime, script, questions):
    """Condition: an unknown call id; answering the same call twice.
    Expected: False, and no error."""
    assert await questions.answer("nope", [{"text": "x"}]) is False
    sid = runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR))
    await _pending(questions, sid)
    assert await questions.answer("c1", [{"text": "x"}]) is True
    assert await questions.answer("c1", [{"text": "y"}]) is False
    await runtime["host"].wait(aid)


async def test_answer_text_is_one_reply_to_the_whole_call(runtime, script, questions):
    """Condition: a chat message to a two-question call.
    Expected: the reply is the call's result once, marked as a chat answer."""
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR, PARTS))
    await _pending(questions, sid)
    assert await questions.answer_text("c1", "whatever you think") is True
    await host.wait(aid)
    assert await _result(host, aid) == (
        "The user answered in chat instead of choosing options:\nwhatever you think"
    )
    [answered] = await _events(runtime, "question.answered")
    assert '"answered"' in answered


@pytest.mark.parametrize("text", ["  ", "x" * 4001], ids=["blank", "too-long"])
async def test_invalid_chat_reply_keeps_call_pending(runtime, script, questions, text):
    """Condition: a blank or over-long chat message.
    Expected: AnswerError; the call stays pending."""
    sid = runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR))
    await _pending(questions, sid)
    with pytest.raises(AnswerError):
        await questions.answer_text("c1", text)
    assert questions.pending_for(aid) == "c1"
    await questions.decline("c1")
    await runtime["host"].wait(aid)


async def test_decline_tells_the_agent_and_lets_it_go_on(runtime, script, questions):
    """Condition: the user skips the questions.
    Expected: the result says the user declined, the run finishes normally,
    and the event says declined; declining again is refused."""
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR, PARTS))
    await _pending(questions, sid)
    assert await questions.decline("c1") is True
    assert await host.wait(aid) == "done"
    assert (await host.get(aid))["status"] == "done"
    assert "declined to answer" in await _result(host, aid)
    assert questions.list(sid) == []
    [answered] = await _events(runtime, "question.answered")
    assert '"declined"' in answered
    assert await questions.decline("c1") is False


async def test_concurrent_calls_resolve_only_their_own_agent(
    runtime, script, questions
):
    """Condition: two agents each wait on their own ask_user call.
    Expected: both listed; each answer reaches only its own agent."""
    host, sid = runtime["host"], runtime["session"]["id"]
    first = await _start(runtime, script, questions, _ask("c1", COLOR))
    second = await _start(
        runtime, script, questions, _ask("c2", COLOR), role="information_digester"
    )
    rows = await _pending(questions, sid, count=2)
    assert {(r["call_id"], r["agent_run_id"]) for r in rows} == {
        ("c1", first),
        ("c2", second),
    }
    await questions.answer("c2", [{"text": "for second"}])
    assert await host.wait(second) == "done"
    assert (await host.get(first))["status"] == "pending"
    await questions.answer("c1", [{"text": "for first"}])
    assert await host.wait(first) == "done"
    assert "for first" in str(await _result(host, first))
    assert "for second" not in str(await _result(host, first))
    assert "for second" in str(await _result(host, second))


async def test_other_tools_are_not_intercepted(questions):
    """Condition: a call to any tool other than ask_user.
    Expected: None, so the approval guard decides."""
    call = {"id": "c1", "name": "bash", "arguments": {"command": "ls"}}
    assert await questions.intercept("s", "a", call) is None


async def test_ask_user_tool_body_fails_loudly_without_guard():
    """Condition: the ask_user tool is invoked directly (no guard installed).
    Expected: an error string instead of hanging."""
    result = await ask_user_tool().invoke(questions=[COLOR])
    assert result.startswith("error:")


async def test_cancel_while_waiting_cancels_the_call(runtime, script, questions):
    """Condition: the asking agent is cancelled while it waits.
    Expected: nothing pending; question.answered announces cancelled; a late
    answer is refused."""
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await _start(runtime, script, questions, _ask("c1", COLOR))
    await _pending(questions, sid)
    await host.cancel(aid)
    await host.wait(aid)
    assert questions.list(sid) == []
    assert (await host.get(aid))["status"] == "cancelled"
    [answered] = await _events(runtime, "question.answered")
    assert '"cancelled"' in answered
    assert await questions.answer("c1", [{"text": "late"}]) is False


async def test_recover_marks_agent_waiting_on_question_interrupted(runtime):
    """Condition: a previous process left an agent ``pending`` while it waited.
    Expected: AgentHost.recover marks it interrupted; a fresh Questions (as
    after a restart) has nothing pending."""
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await host.create(sid, "task_analyzer")
    await host.set_status(aid, "pending")
    assert await host.recover() == 1
    assert (await host.get(aid))["status"] == "interrupted"
    assert Questions(host).list(sid) == []
