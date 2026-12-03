import json

import httpx

from orchestrator.llm import HF_URL, LLMClient


def _clear_all(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "HF_API_KEY",
                "HUGGING_FACE_HUB_TOKEN", "LLM_MODEL", "HF_MODEL"):
        monkeypatch.delenv(var, raising=False)


def test_no_keys_means_unavailable(monkeypatch):
    _clear_all(monkeypatch)
    client = LLMClient()
    assert not client.available
    assert client.complete("hello") is None


def test_anthropic_preferred_when_both_set(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    assert LLMClient().provider == "anthropic"


def test_anthropic_uses_current_sonnet_default(monkeypatch):
    _clear_all(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert LLMClient().model == "claude-sonnet-5-5"


def test_huggingface_selected_when_only_hf_key_set(monkeypatch):
    _clear_all(monkeypatch)
    monkeypatch.setenv("HF_API_KEY", "hf-test-token")
    client = LLMClient()
    assert client.available
    assert client.provider == "huggingface"
    assert client.model == "Qwen/Qwen2.5-Coder-32B-Instruct"


def test_huggingface_hub_token_fallback(monkeypatch):
    _clear_all(monkeypatch)
    monkeypatch.setenv("HUGGING_FACE_HUB_TOKEN", "hf-test-token")
    assert LLMClient().provider == "huggingface"


def test_hf_model_override_wins_over_llm_model(monkeypatch):
    _clear_all(monkeypatch)
    monkeypatch.setenv("HF_API_KEY", "hf-test-token")
    monkeypatch.setenv("LLM_MODEL", "some/other-model")
    monkeypatch.setenv("HF_MODEL", "Qwen/Qwen2.5-7B-Instruct")
    assert LLMClient().model == "Qwen/Qwen2.5-7B-Instruct"


def test_priority_anthropic_then_openai_then_huggingface(monkeypatch):
    _clear_all(monkeypatch)
    monkeypatch.setenv("HF_API_KEY", "hf-test-token")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert LLMClient().provider == "anthropic"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert LLMClient().provider == "openai"
    monkeypatch.delenv("OPENAI_API_KEY")
    assert LLMClient().provider == "huggingface"


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeClient:
    """Stand-in for httpx.Client capturing the request."""

    last = None

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, json=None, headers=None):
        _FakeClient.last = {"url": url, "json": json, "headers": headers}
        return _FakeResponse({"choices": [
            {"message": {"content": "hello from hf"}}]})


def test_huggingface_call_posts_to_router(monkeypatch):
    _clear_all(monkeypatch)
    monkeypatch.setenv("HF_API_KEY", "hf-test-token")
    monkeypatch.setattr(httpx, "Client", _FakeClient)
    client = LLMClient()
    assert client.complete("hi", system="be helpful") == "hello from hf"
    sent = _FakeClient.last
    assert sent["url"] == HF_URL
    assert sent["headers"]["Authorization"] == "Bearer hf-test-token"
    assert sent["json"]["model"] == "Qwen/Qwen2.5-Coder-32B-Instruct"
    assert sent["json"]["messages"][0] == {"role": "system",
                                           "content": "be helpful"}
    assert sent["json"]["messages"][1]["content"] == "hi"


def test_huggingface_failure_falls_back(monkeypatch):
    _clear_all(monkeypatch)
    monkeypatch.setenv("HF_API_KEY", "hf-test-token")

    class _FailingClient(_FakeClient):
        def post(self, url, json=None, headers=None):
            raise httpx.HTTPError("boom")

    monkeypatch.setattr(httpx, "Client", _FailingClient)
    assert LLMClient().complete("hi") is None


def test_http_error_logs_provider_message_without_leaking_key(monkeypatch, capsys):
    _clear_all(monkeypatch)
    secret = "anthropic-test-secret"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    client = LLMClient()
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(
        400,
        json={"error": {"message": f"Unknown model for key {secret}"}},
        request=request,
    )
    error = httpx.HTTPStatusError("bad request", request=request, response=response)

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(client, "_anthropic", fail)
    assert client.complete("hello") is None
    output = capsys.readouterr().out
    assert "HTTP 400" in output
    assert "Unknown model" in output
    assert secret not in output
    assert "[redacted]" in output
    assert client.last_error is not None
    assert secret not in client.last_error


def test_http_error_logs_sanitized_non_json_body(monkeypatch, capsys):
    _clear_all(monkeypatch)
    secret = "anthropic-test-secret"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    client = LLMClient()
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(400, text=f"proxy rejected {secret}", request=request)
    error = httpx.HTTPStatusError("bad request", request=request, response=response)

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(client, "_anthropic", fail)

    assert client.complete("hello") is None
    output = capsys.readouterr().out
    assert "proxy rejected" in output
    assert secret not in output
    assert "[redacted]" in output
    assert client.last_error is not None
    assert secret not in client.last_error
