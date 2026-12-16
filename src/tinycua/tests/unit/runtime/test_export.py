import json

from tinycua.runtime.agents import AgentSpec
from tinycua.runtime.export import export_session


async def test_export_session_json_and_jsonl(runtime, script):
    """Condition: main + child agent with messages.

    Expected: tree JSON and flat JSONL.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    main = await host.create(sid, "main")
    child = await host.create(sid, "task_executor", parent_id=main)
    for aid, role in ((main, "main"), (child, "task_executor")):
        await host.start(
            aid, AgentSpec(role, "s", []), [{"role": "user", "content": role}]
        )
        await host.wait(aid)
    tree = json.loads(await export_session(runtime["db"], sid, "json"))
    assert tree["session"]["id"] == sid
    assert tree["agents"][0]["role"] == "main"
    assert tree["agents"][0]["children"][0]["role"] == "task_executor"
    assert tree["agents"][0]["messages"][0]["content"] == "main"
    lines = [
        json.loads(x)
        for x in (await export_session(runtime["db"], sid, "jsonl")).splitlines()
    ]
    assert {(x["role"], x["agent_role"]) for x in lines} >= {
        ("user", "main"),
        ("user", "task_executor"),
    }
