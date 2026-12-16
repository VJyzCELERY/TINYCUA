"""Live smoke: a real (vision) model takes a screenshot of the virtual display."""

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from tinycua_sdk import Agent
from tinycua_sdk.agent.run import AgentRun

from tinycua.cua.display import DisplayManager
from tinycua.cua.frames import FrameStore
from tinycua.cua.tools import screen_tools

CLIENT = Path(__file__).parent.parent / "unit" / "cua" / "x_client.py"


@pytest.mark.live_llm
@pytest.mark.skipif(shutil.which("Xvfb") is None, reason="needs Xvfb")
async def test_live_model_captures_and_describes_screen(tmp_path, live_model):
    """Condition: a titled window on the virtual display; the model is asked
    to look at the screen. Expected: it calls screen_capture (a frame is
    stored) and answers with a non-empty description."""
    displays = DisplayManager(tmp_path / "data")
    frames = FrameStore(tmp_path / "data")
    try:
        disp = await displays.ensure("live")
        disp.launch(
            subprocess.list2cmdline(
                [sys.executable, str(CLIENT), "app.log", "Hello TinyCUA"]
            ),
            tmp_path,
        )
        await asyncio.sleep(1.0)
        agent = Agent(
            name="screen",
            instructions="Use screen_capture to look at the screen, then describe it.",
            llm_model=live_model,
            tools=screen_tools(displays, "live", tmp_path, frames, can_act=False),
        )
        ask = "Take a screenshot and describe what you see."
        async with agent:
            answer = (
                await AgentRun(agent, [{"role": "user", "content": ask}]).start().wait()
            )
    finally:
        displays.stop_all()
    assert frames.latest("live") is not None
    assert answer
    assert answer.strip()
