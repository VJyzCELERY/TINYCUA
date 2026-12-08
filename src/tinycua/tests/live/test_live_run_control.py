import asyncio
import io

import pytest
from PIL import Image
from tinycua_sdk import Agent, AgentRun, ContentPart, FileAttachment, RunStatus, tool


@tool
def snapshot() -> dict:
    """Take a picture of the screen."""
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (220, 20, 20)).save(buffer, format="PNG")
    image = FileAttachment.from_bytes(buffer.getvalue(), "image/png", "screen.png")
    return {
        "content": [
            ContentPart(type="text", text="Screenshot attached."),
            ContentPart(type="file", file=image),
        ]
    }


@pytest.mark.live_llm
async def test_live_image_tool_result_reaches_vision_model(live_model):
    """Condition: tool returns a red image. Expected: model names the color red."""
    agent = Agent(
        name="vision",
        instructions="Call snapshot, then state the single dominant color.",
        llm_model=live_model,
        tools=[snapshot],
    )
    run = AgentRun(agent, [{"role": "user", "content": "What color is the screen?"}])
    answer = await run.start().wait()
    assert "red" in (answer or "").lower()


@pytest.mark.live_llm
async def test_live_pause_steer_resume(live_model):
    """Condition: pause a live run, steer, resume. Expected: done, steer honored."""
    agent = Agent(name="steer", instructions="Answer briefly.", llm_model=live_model)
    run = AgentRun(
        agent, [{"role": "user", "content": "Write one sentence about cats."}]
    )
    run.start()
    await asyncio.sleep(0.3)
    run.pause()
    await run.wait_status(RunStatus.PAUSED)
    run.steer("Actually write about dogs instead, and mention the word 'dog'.")
    run.resume()
    answer = await run.wait()
    assert run.status is RunStatus.DONE
    assert "dog" in (answer or "").lower()
