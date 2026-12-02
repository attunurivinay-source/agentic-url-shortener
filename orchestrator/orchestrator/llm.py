"""Pluggable LLM client.

If ANTHROPIC_API_KEY is set, calls the Anthropic Messages API; else if
OPENAI_API_KEY is set, calls OpenAI Chat Completions. If neither is set the
client reports unavailable and stages fall back to deterministic logic —
the run stays fully functional, and the fallback is logged (never silent).

No credentials are ever hardcoded or written to disk. Keys come only from
the environment. Model can be overridden with LLM_MODEL.
"""

import json
import os

import httpx

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"


class LLMClient:
    def __init__(self) -> None:
        self.anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
        self.openai_key = os.environ.get("OPENAI_API_KEY")
        self.model = os.environ.get("LLM_MODEL")
        if self.anthropic_key:
            self.provider = "anthropic"
            self.model = self.model or "claude-sonnet-4-20250514"
        elif self.openai_key:
            self.provider = "openai"
            self.model = self.model or "gpt-4o-mini"
        else:
            self.provider = None

    @property
    def available(self) -> bool:
        return self.provider is not None

    def complete(self, prompt: str, system: str | None = None,
                 max_tokens: int = 2048) -> str | None:
        """Return the model's text, or None when no LLM is configured or the
        call fails (callers fall back to deterministic logic)."""
        if not self.available:
            return None
        try:
            if self.provider == "anthropic":
                return self._anthropic(prompt, system, max_tokens)
            return self._openai(prompt, system, max_tokens)
        except Exception as exc:  # network / auth / rate limit — fall back
            print(f"[llm] {self.provider} call failed ({exc}); using deterministic fallback")
            return None

    def _anthropic(self, prompt: str, system: str | None, max_tokens: int) -> str:
        body = {"model": self.model, "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": prompt}]}
        if system:
            body["system"] = system
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(ANTHROPIC_URL, json=body, headers={
                "x-api-key": self.anthropic_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            })
            resp.raise_for_status()
        blocks = resp.json().get("content", [])
        return "".join(b.get("text", "") for b in blocks if b.get("type") == "text")

    def _openai(self, prompt: str, system: str | None, max_tokens: int) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(OPENAI_URL, json={
                "model": self.model, "messages": messages, "max_tokens": max_tokens,
            }, headers={"Authorization": f"Bearer {self.openai_key}"})
            resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]
