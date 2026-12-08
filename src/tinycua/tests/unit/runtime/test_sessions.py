import pytest

from tinycua.runtime.sessions import SessionError


async def test_create_session_with_default_workdir(runtime):
    """Condition: no workdir given. Expected: dir auto-created under data dir."""
    s = await runtime["sessions"].create(title="x")
    assert s["workdir"].endswith(s["id"])
    from pathlib import Path

    assert Path(s["workdir"]).is_dir()


@pytest.mark.parametrize("bad", ["relative/path", "/definitely/not/here", "FILE"])
async def test_create_session_rejects_invalid_workdir(runtime, tmp_path, bad):
    """Condition: relative, missing, or file path. Expected: SessionError."""
    if bad == "FILE":
        bad = str(tmp_path / "f.txt")
        (tmp_path / "f.txt").write_text("x")
    with pytest.raises(SessionError):
        await runtime["sessions"].create(title="x", workdir=bad)


async def test_profile_resolves_to_language_model(runtime):
    """Condition: session bound to a profile. Expected: model fields from profile."""
    sessions = runtime["sessions"]
    pid = await sessions.save_profile(
        name="local", base_url="http://h/v1", model="m1", api_key="k"
    )
    s = await sessions.create(title="x", model_profile_id=pid)
    model = await sessions.resolve_model(s["id"])
    assert (model.model_name, model.base_url) == ("m1", "http://h/v1")
    assert model.api_key.get_secret_value() == "k"
    assert "api_key" not in (await sessions.list_profiles())[0]


async def test_resolve_model_without_profile_errors(runtime):
    """Condition: no profile configured.

    Expected: SessionError telling user to add one.
    """
    with pytest.raises(SessionError, match="profile"):
        await runtime["sessions"].resolve_model(runtime["session"]["id"])
