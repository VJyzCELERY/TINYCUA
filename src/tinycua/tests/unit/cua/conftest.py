import pytest
from xhelpers import RecordingBus, make_tools

from tinycua.cua.display import DisplayManager
from tinycua.cua.frames import FrameStore


@pytest.fixture(autouse=True)
def hostile_env(monkeypatch):
    """Point the user's display variables somewhere that must never be used."""
    monkeypatch.setenv("DISPLAY", ":4242")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-user")


@pytest.fixture
def manager(tmp_path):
    displays = DisplayManager(tmp_path / "data")
    yield displays
    displays.stop_all()


@pytest.fixture
def bus():
    return RecordingBus()


@pytest.fixture
def frames(tmp_path, bus):
    return FrameStore(tmp_path / "data", bus)


@pytest.fixture
def workdir(tmp_path):
    path = tmp_path / "work"
    path.mkdir()
    return path


@pytest.fixture
def tools(manager, frames, workdir):
    return make_tools(manager, frames, workdir)
