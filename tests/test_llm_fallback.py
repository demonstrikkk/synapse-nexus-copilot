from __future__ import annotations

import httpx
from pydantic import BaseModel

from agent_orchestrator.config import LLMConfig
from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.intelligence.llm import LLMClient


class Answer(BaseModel):
    answer: str


def test_fallback_provider_is_used_when_primary_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "groq.test" in str(request.url):
            return httpx.Response(500, text="upstream down")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer":"ok"}'}}]},
        )

    primary = LLMConfig(
        provider="openai",
        base_url="https://groq.test/v1",
        api_key="primary-key",
        model="primary-model",
    )
    fallback = LLMConfig(
        provider="openai",
        base_url="https://sie.test/v1",
        api_key="fallback-key",
        model="fallback-model",
    )
    client = LLMClient(
        primary,
        fallback=fallback,
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )

    result = client.complete_json(system="s", user="u", schema=Answer, purpose="test")

    assert result is not None and result.answer == "ok"
    assert any("groq.test" in url for url in calls)
    assert any("sie.test" in url for url in calls)


def test_fallback_is_not_enabled_without_a_model_or_key():
    disabled = LLMConfig(provider="openai", base_url="https://sie.test/v1", model="m")
    client = LLMClient(LLMConfig(), fallback=disabled)
    assert client.enabled is False
    assert client.complete_json(system="s", user="u", schema=Answer, purpose="test") is None
