"""The ``tinycua`` CLI client against a live server (tinycua_backend/cli.py)."""

import json
import socket

import pytest
from conftest import PROFILE, call

from tinycua_backend import cli


def run(url, capsys, *argv):
    """Run the CLI; return (exit code, stdout, stderr)."""
    code = cli.main(["--url", url, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def session_id(live_url, capsys, tmp_path):
    args = ["profiles", "add", "--name", "p", "--base-url", PROFILE["base_url"]]
    assert run(live_url, capsys, *args, "--model", "m", "--api-key", "k")[0] == 0
    code, out, _ = run(
        live_url,
        capsys,
        "sessions",
        "create",
        "--title",
        "t",
        "--workdir",
        str(tmp_path),
    )
    assert code == 0
    return json.loads(out)["id"]


def test_cli_session_profile_and_settings_commands(live_url, capsys, session_id):
    """Condition: list sessions/profiles, set and read settings.

    Expected: JSON output; settings values parse as JSON; bad keys fail.
    """
    code, out, _ = run(live_url, capsys, "sessions", "list")
    assert [s["id"] for s in json.loads(out)] == [session_id]
    profiles = json.loads(run(live_url, capsys, "profiles", "list")[1])
    assert profiles[0]["has_api_key"] is True
    code, out, _ = run(
        live_url,
        capsys,
        "settings",
        "--set",
        "max_parallel_llm=2",
        "--set",
        "searxng_url=http://127.0.0.1:1",
        "--set",
        "max_iterations=0",
    )
    assert code == 0
    settings = json.loads(out)
    assert (
        settings["max_parallel_llm"],
        settings["searxng_url"],
        settings["max_iterations"],
    ) == (2, "http://127.0.0.1:1", 0)
    assert json.loads(run(live_url, capsys, "settings")[1]) == settings
    assert run(live_url, capsys, "settings", "--set", "oops")[0] == 2


def test_cli_profile_flags_and_session_profile(live_url, capsys, tmp_path):
    """Condition: add a vision profile with a context size; create a session on it.

    Expected: the profile stores both flags; the session uses the profile; a
    non-positive context size is rejected by the server.
    """
    args = ["profiles", "add", "--name", "v", "--base-url", PROFILE["base_url"]]
    code, out, _ = run(
        live_url,
        capsys,
        *args,
        "--model",
        "m",
        "--supports-vision",
        "--max-context",
        "8192",
    )
    assert code == 0
    profile = json.loads(out)
    assert (profile["supports_vision"], profile["max_context"]) == (True, 8192)
    code, out, _ = run(
        live_url,
        capsys,
        "sessions",
        "create",
        "--workdir",
        str(tmp_path),
        "--profile",
        profile["id"],
    )
    assert code == 0
    assert json.loads(out)["model_profile_id"] == profile["id"]
    code, _, err = run(live_url, capsys, *args, "--model", "m", "--max-context", "0")
    assert code == 1
    assert "max_context" in err


def test_cli_send_wait_prints_reply_and_tree(live_url, capsys, script, session_id):
    """Condition: ``send --wait`` with a worker.

    Expected: the reply, then a tree with main and its indented Information Digester.
    """
    script.queue["main"] = [
        [call("start_worker", goals=["g"]), {"content": "Working."}],
        [{"content": "All done."}],
    ]
    code, out, _ = run(live_url, capsys, "send", session_id, "go", "--wait")

    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "All done."
    assert "status: settled" in out
    assert any(line.startswith("- main main-") for line in lines)
    assert any(
        line.startswith("  - information_digester information_digester-")
        for line in lines
    )
    code, out, _ = run(live_url, capsys, "agents", session_id)
    assert [a["role"] for a in json.loads(out)] == ["main", "information_digester"]


def test_cli_send_stream_prints_deltas_and_tools(live_url, capsys, script, session_id):
    """Condition: ``send --stream`` while main calls a tool then answers.

    Expected: the tool call and the streamed answer, then exit 0.
    """
    script.queue["main"] = [
        [call("list_workers"), {"content": "No workers here."}],
    ]
    run(live_url, capsys, "send", session_id, "warm up")

    script.queue["main"] = [[call("list_workers"), {"content": "Streamed answer."}]]
    code, out, _ = run(live_url, capsys, "send", session_id, "hi", "--stream")

    assert code == 0
    assert "list_workers" in out
    assert "Streamed answer." in out
    assert "No workers here." not in out


def test_cli_send_plain_control_approve_export(
    live_url, capsys, script, session_id, tmp_path
):
    """Condition: plain send, agent control, approval of unknown id, export.

    Expected: reply printed; control returns the agent; API errors exit 1
    with the message on stderr; export writes the file.
    """
    script.turns["main"] = [{"content": "plain"}]
    assert run(live_url, capsys, "send", session_id, "hi")[1] == "plain\n"
    [main] = json.loads(run(live_url, capsys, "agents", session_id)[1])

    code, out, err = run(live_url, capsys, "control", main["id"], "cancel")
    assert (code, err) == (1, "error: agent has ended\n")
    code, out, _ = run(live_url, capsys, "control", main["id"], "pause")
    assert code == 1
    code, _, err = run(live_url, capsys, "approve", "apr-x", "--deny")
    assert (code, err) == (1, "error: approval not found\n")

    target = tmp_path / "out.jsonl"
    code, _, _ = run(
        live_url, capsys, "export", session_id, "--format", "jsonl", "-o", str(target)
    )
    assert code == 0
    assert json.loads(target.read_text().splitlines()[-1])["content"] == "plain"
    code, out, _ = run(live_url, capsys, "export", session_id)
    assert json.loads(out)["session"]["id"] == session_id


def test_cli_unreachable_server_fails_cleanly(capsys):
    """Condition: nothing listens on the URL. Expected: exit 1, short message."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    code, _, err = run(f"http://127.0.0.1:{port}", capsys, "sessions", "list")

    assert code == 1
    assert err.startswith("error: cannot reach")
