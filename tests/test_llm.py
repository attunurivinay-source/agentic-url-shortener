import os

from orchestrator.llm import LLMClient


def test_no_keys_means_unavailable(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = LLMClient()
    assert not client.available
    assert client.complete("hello") is None


def test_anthropic_preferred_when_both_set(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    assert LLMClient().provider == "anthropic"
