"""Session work route: per-worker goal, task list and facts."""

from tinycua.runtime.work import WorkStore


async def test_session_work_lists_each_worker_goal_tasks_and_facts(
    app, client, session
):
    """Condition: two workers; the first has goal v2, nested tasks and a fact.

    Expected: one entry per worker in creation order; the first carries its
    latest goal, version and summary, tasks with parent ids and the fact; the second
    has no goal, version, summary, tasks or facts. Non-worker agents are left out.
    """
    rt = app.state.runtime
    sid = session["id"]
    await rt.host.create(sid, "main", agent_id="main-x")
    first = await rt.host.create(
        sid, "information_digester", agent_id="w-1", worker_id="w-1", title="Port"
    )
    second = await rt.host.create(
        sid, "information_digester", agent_id="w-2", worker_id="w-2"
    )
    store = WorkStore(rt.db)
    await store.set_goal(first, "objective: A")
    await store.set_goal(first, "objective: **B**", "Build B.")
    [parent] = await store.create_tasks(first, [{"title": "find port"}])
    [child] = await store.create_tasks(
        first, [{"title": "grep", "description": "config"}], parent_id=parent
    )
    await store.update_task(first, child, status="done", result="8080")
    await store.record_fact(first, "port is 8080", "app.toml", agent_run_id="r-1")

    response = await client.get(f"/api/sessions/{sid}/work")

    assert response.status_code == 200
    one, two = response.json()
    assert (one["worker_id"], one["title"], one["status"]) == (first, "Port", "pending")
    assert (one["goal"], one["goal_version"]) == ("objective: **B**", 2)
    assert one["goal_summary"] == "Build B."
    assert one["tasks"] == [
        {
            "id": parent,
            "parent_id": None,
            "title": "find port",
            "description": "",
            "status": "pending",
            "result": "",
        },
        {
            "id": child,
            "parent_id": parent,
            "title": "grep",
            "description": "config",
            "status": "done",
            "result": "8080",
        },
    ]
    [fact] = one["facts"]
    assert {k: fact[k] for k in ("agent_run_id", "statement", "source")} == {
        "agent_run_id": "r-1",
        "statement": "port is 8080",
        "source": "app.toml",
    }
    assert set(fact) == {"id", "agent_run_id", "statement", "source", "created_at"}
    assert two == {
        "worker_id": second,
        "title": "information_digester",
        "status": "pending",
        "goal": None,
        "goal_version": None,
        "goal_summary": None,
        "tasks": [],
        "facts": [],
    }


async def test_session_work_unknown_session_is_not_found(client):
    """Condition: no such session. Expected: 404 with the contract error body."""
    response = await client.get("/api/sessions/nope/work")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "session not found"}
    }
