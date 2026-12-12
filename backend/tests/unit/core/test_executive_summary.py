"""executive_summary.py - see Milestone 6 plan subtask B3
(docs/plans/milestone-6-report-generation.md). `ChatOllama` is mocked at the
module's own `ChatOllama` attribute (same convention test_reporting_agent.py
uses for the real agent's `changeModel`), not monkeypatched inside
langchain_ollama itself, so the test exercises exactly the name the module
calls."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core import executive_summary
from src.utils.exceptions import (
    ExecutiveSummaryGenerationException,
    ModelNotSelectedException,
)


def _refusing_chat_ollama():
    """A ChatOllama stand-in whose constructor fails loudly - used to prove
    the empty-model guard short-circuits before any client is built. If the
    test passed anyway with this swapped in, the guard would be gone."""
    return MagicMock(side_effect=AssertionError("ChatOllama should not be constructed"))


@pytest.mark.asyncio
async def test_empty_model_name_raises_without_constructing_chat_ollama(monkeypatch):
    monkeypatch.setattr(executive_summary, "ChatOllama", _refusing_chat_ollama())

    with pytest.raises(ModelNotSelectedException):
        await executive_summary.generate_executive_summary(
            model_name="",
            project_name="Acme Corp",
            severity_counts={"critical": 1},
            vulnerabilities_by_target={},
        )


@pytest.mark.asyncio
async def test_returns_model_content_and_prompt_mentions_project_and_findings(monkeypatch):
    fake_response = MagicMock()
    fake_response.content = "Overall, the engagement found a critical SQL injection issue."

    fake_llm = MagicMock()
    fake_llm.ainvoke = AsyncMock(return_value=fake_response)
    chat_ollama_mock = MagicMock(return_value=fake_llm)
    monkeypatch.setattr(executive_summary, "ChatOllama", chat_ollama_mock)

    result = await executive_summary.generate_executive_summary(
        model_name="llama3",
        project_name="Acme Corp",
        severity_counts={"critical": 1, "high": 2},
        vulnerabilities_by_target={
            "api.acme.test": [{"name": "SQL Injection", "severity": "critical"}],
        },
    )

    assert result == "Overall, the engagement found a critical SQL injection issue."

    fake_llm.ainvoke.assert_awaited_once()
    prompt = fake_llm.ainvoke.await_args.args[0]
    assert "Acme Corp" in prompt
    assert "SQL Injection" in prompt or "critical" in prompt


@pytest.mark.asyncio
async def test_ainvoke_failure_is_wrapped_not_propagated_raw(monkeypatch):
    fake_llm = MagicMock()
    fake_llm.ainvoke = AsyncMock(side_effect=Exception("boom"))
    monkeypatch.setattr(executive_summary, "ChatOllama", MagicMock(return_value=fake_llm))

    with pytest.raises(ExecutiveSummaryGenerationException):
        await executive_summary.generate_executive_summary(
            model_name="llama3",
            project_name="Acme Corp",
            severity_counts={"critical": 1},
            vulnerabilities_by_target={},
        )
