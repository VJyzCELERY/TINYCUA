import pytest
from tinycua_sdk import Agent, tool


@tool
def add(a: int, b: int) -> int:
    """Add two integers.

    Args:
        a: First number.
        b: Second number.
    """
    return a + b


@pytest.mark.live_llm
async def test_live_model_calls_tool_and_answers(live_model):
    """Condition: live model with an add tool. Expected: final answer contains 42."""
    agent = Agent(
        name="smoke",
        instructions="Use the add tool for arithmetic, then answer with the number.",
        llm_model=live_model,
        tools=[add],
    )
    async with agent:
        answer = await agent.run("What is 19 + 23?")
    assert "42" in answer
