"""Pending ask_user question routes: list and answer."""

import asyncio
import contextlib

import pytest

QUESTIONS = [
    {
        "question": "Which parts?",
        "multi_select": True,
        "options": [{"label": "API"}, {"label": "Web"}, {"label": "Docs"}],
    },
    {"question": "Which color?", "options": [{"label": "Red"}, {"label": "Blue"}]},
]


async def _ask(app, session, call_id="c1"):
    """Start an ask_user call for a Task Analyzer; return (agent id, task)."""
    rt = app.state.runtime
    aid = await rt.host.create(session["id"], "task_analyzer")
    call = {"id": call_id, "name": "ask_user", "arguments": {"questions": QUESTIONS}}
    task = asyncio.create_task(rt.questions.intercept(session["id"], aid, call))
    while not rt.questions.list(session["id"]):
        await asyncio.sleep(0.01)
    return aid, task


async def _stop(task):
    """Cancel a waiting ask_user call and let it clean up."""
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def test_list_pending_questions(client, session, app):
    """Condition: one agent waits on an ask_user call.

    Expected: the session lists it with its call id, agent and questions.
    """
    aid, task = await _ask(app, session)

    response = await client.get(f"/api/sessions/{session['id']}/questions")

    assert response.status_code == 200
    [row] = response.json()
    assert (row["call_id"], row["agent_run_id"]) == ("c1", aid)
    assert row["questions"][0]["multi_select"] is True
    assert row["questions"][1]["multi_select"] is False
    assert isinstance(row["created_at"], float)
    await _stop(task)


async def test_answer_with_single_and_multiple_choices(client, session, app):
    """Condition: answer a multi-select question with two choices and a
    single-select one with one choice, with notes on two options.

    Expected: 200 answered; the asking call gets the formatted answer; the
    session lists nothing pending; answering again is 404.
    """
    _aid, task = await _ask(app, session)
    body = {
        "answers": [
            {"choices": [0, 2], "notes": {"2": "short"}},
            {"choices": [1], "notes": {"1": "light"}},
        ]
    }

    response = await client.post("/api/questions/c1/answer", json=body)

    assert response.status_code == 200
    out = response.json()
    assert (out["call_id"], out["status"]) == ("c1", "answered")
    assert out["answers"][0]["choices"] == [0, 2]
    assert await task == (
        "Q1: Which parts?\nA: API, Docs (note: short)\n\n"
        "Q2: Which color?\nA: Blue (note: light)"
    )
    assert (await client.get(f"/api/sessions/{session['id']}/questions")).json() == []
    again = await client.post("/api/questions/c1/answer", json=body)
    assert again.status_code == 404


@pytest.mark.parametrize(
    ("body", "status", "result"),
    [
        ({"reply": "just the API"}, "answered", "just the API"),
        ({"declined": True}, "declined", "declined to answer"),
    ],
    ids=["chat-reply", "declined"],
)
async def test_reply_or_decline_settles_the_whole_call(
    client, session, app, body, status, result
):
    """Condition: the user replies in their own words, or skips.

    Expected: 200 with the status; the asking call gets that as its result.
    """
    _aid, task = await _ask(app, session)

    response = await client.post("/api/questions/c1/answer", json=body)

    assert response.status_code == 200
    assert response.json()["status"] == status
    assert result in await task


@pytest.mark.parametrize(
    "body",
    [{"answers": [{"text": "x"}]}, {"reply": "x"}, {"declined": True}],
    ids=["answers", "reply", "declined"],
)
async def test_answer_unknown_question_is_404(client, body):
    """Condition: no such pending call. Expected: 404 not_found."""
    response = await client.post("/api/questions/nope/answer", json=body)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "body",
    [
        {"answers": [{"text": "only one"}]},
        {"answers": [{"choices": [0]}, {"choices": [0, 1]}]},
        {"answers": [{"choices": [9]}, {"text": "x"}]},
        {"answers": [{}, {"text": "x"}]},
        {"answers": [{"choices": ["0"]}, {"text": "x"}]},
        {"answers": [{"text": "x" * 4001}, {"text": "x"}]},
        {"answers": [{"choices": [0], "notes": {"1": "x"}}, {"text": "x"}]},
        {"answers": []},
        {"reply": "  "},
        {"reply": "x" * 4001},
        {"declined": False},
        {"reply": "x", "declined": True},
        {},
    ],
    ids=[
        "wrong-count",
        "two-on-single-select",
        "out-of-range",
        "empty-answer",
        "string-index",
        "long-text",
        "note-on-unchosen-option",
        "no-answers",
        "blank-reply",
        "long-reply",
        "declined-false",
        "reply-and-declined",
        "missing",
    ],
)
async def test_invalid_answer_is_422_and_stays_pending(client, session, app, body):
    """Condition: an answer that does not fit the questions.

    Expected: 422; the call is still pending.
    """
    _aid, task = await _ask(app, session)

    response = await client.post("/api/questions/c1/answer", json=body)

    assert response.status_code == 422
    pending = (await client.get(f"/api/sessions/{session['id']}/questions")).json()
    assert [r["call_id"] for r in pending] == ["c1"]
    await _stop(task)


async def test_list_questions_unknown_session_is_404(client):
    """Condition: unknown session id. Expected: 404."""
    assert (await client.get("/api/sessions/nope/questions")).status_code == 404


async def test_chat_message_too_long_for_mains_question_is_422(client, session, app):
    """Condition: main waits on a question; the chat answer is over the limit.

    Expected: 422, and main's call stays pending.
    """
    rt = app.state.runtime
    mid = await rt.conductor.main_id(session["id"])
    call = {"id": "m1", "name": "ask_user", "arguments": {"questions": QUESTIONS}}
    task = asyncio.create_task(rt.questions.intercept(session["id"], mid, call))
    while not rt.questions.list(session["id"]):
        await asyncio.sleep(0.01)

    response = await client.post(
        f"/api/sessions/{session['id']}/messages", json={"text": "x" * 4001}
    )

    assert response.status_code == 422
    assert rt.questions.pending_for(mid) == "m1"
    await _stop(task)
