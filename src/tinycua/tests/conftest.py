"""Shared pytest configuration: live-model gating."""

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env.test")


def pytest_collection_modifyitems(config, items):
    """Skip ``live_llm`` tests unless TINYCUA_LIVE_LLM=1."""
    if os.environ.get("TINYCUA_LIVE_LLM") == "1":
        return
    skip = pytest.mark.skip(reason="set TINYCUA_LIVE_LLM=1 to run live-model tests")
    for item in items:
        if "live_llm" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def live_model():
    """Return the live model settings from the environment."""
    from tinycua_sdk.agent.llm_model import LanguageModel

    return LanguageModel(
        provider="openai-chat-completions",
        model_name=os.environ["TINYCUA_TEST_MODEL"],
        base_url=os.environ.get("TINYCUA_TEST_BASE_URL", "http://127.0.0.1:9091/v1"),
        api_key=os.environ.get("TINYCUA_TEST_API_KEY", "dummy"),
    )
