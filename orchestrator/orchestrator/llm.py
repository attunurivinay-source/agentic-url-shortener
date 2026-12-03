"""Pluggable LLM client.

Provider priority: ANTHROPIC_API_KEY (Anthropic Messages API), else
OPENAI_API_KEY (OpenAI Chat Completions), else HF_API_KEY (or
HUGGING_FACE_HUB_TOKEN) via Hugging Face's OpenAI-compatible router
(https://router.huggingface.co/v1/chat/completions, default model
Qwen/Qwen2.5-Coder-32B-Instruct, overridable with HF_MODEL). If none is
set the client reports unavailable and stages fall back to deterministic
logic — the run stays fully functional, and the fallback is logged (never
silent).

No credentials are ever hardcoded or written to disk. Keys come only from
the environment. Model can be overridden with LLM_MODEL (HF_MODEL wins
for the Hugging Face provider).
"""

import json
import os

import httpx

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
HF_URL = "https://router.huggingface.co/v1/chat/completions"
HF_DEFAULT_MODEL = "Qwen/Qwen2.5-Coder-32B-Instruct"


class LLMClient:
    def __init__(self) -> None:
        self.anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
        self.openai_key = os.environ.get("OPENAI_API_KEY")
        self.hf_key = os.environ.get("HF_API_KEY") or os.environ.get(
            "HUGGING_FACE_HUB_TOKEN")
        self.model = os.environ.get("LLM_MODEL")
        if self.anthropic_key:
            self.provider = "anthropic"
            self.model = self.model or "claude-sonnet-4-20250514"
        elif self.openai_key:
            self.provider = "openai"
            self.model = self.model or "gpt-4o-mini"
        elif self.hf_key:
            self.provider = "huggingface"
            self.model = (os.environ.get("HF_MODEL") or self.model
                          or HF_DEFAULT_MODEL)
        else:
            self.provider = None
        self.last_error: str | None = None

    @property
    def available(self) -> bool:
        return self.provider is not None

    def complete(self, prompt: str, system: str | None = None,
                 max_tokens: int = 2048) -> str | None:
        """Return the model's text, or None when no LLM is configured or the
        call fails (callers fall back to deterministic logic)."""
        if not self.available:
            return None
        self.last_error = None
        try:
            if self.provider == "anthropic":
                return self._anthropic(prompt, system, max_tokens)
            if self.provider == "huggingface":
                return self._huggingface(prompt, system, max_tokens)
            return self._openai(prompt, system, max_tokens)
        except httpx.HTTPStatusError as exc:
            detail = ""
            try:
                payload = exc.response.json()
                error = payload.get("error", {}) if isinstance(payload, dict) else {}
                if isinstance(error, dict):
                    detail = str(error.get("message", ""))
                elif error:
                    detail = str(error)
            except (ValueError, json.JSONDecodeError):
                pass
            if not detail:
                detail = exc.response.text
            for secret in (self.anthropic_key, self.openai_key, self.hf_key):
                if secret:
                    detail = detail.replace(secret, "[redacted]")
            detail = detail[:400]
            suffix = f": {detail}" if detail else ""
            self.last_error = f"HTTP {exc.response.status_code}{suffix}"
            print(f"[llm] {self.provider} rejected the request "
                  f"(HTTP {exc.response.status_code}){suffix}; no completion returned")
        except Exception as exc:  # network / auth / rate limit — fall back
            detail = str(exc)
            for secret in (self.anthropic_key, self.openai_key, self.hf_key):
                if secret:
                    detail = detail.replace(secret, "[redacted]")
            detail = detail[:400]
            self.last_error = f"{type(exc).__name__}: {detail}"
            print(f"[llm] {self.provider} call failed ({detail}); no completion returned")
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
        return self._openai_compatible(OPENAI_URL, self.openai_key,
                                       prompt, system, max_tokens)

    def _huggingface(self, prompt: str, system: str | None,
                     max_tokens: int) -> str:
        """Hugging Face router, OpenAI-compatible chat completions."""
        return self._openai_compatible(HF_URL, self.hf_key,
                                       prompt, system, max_tokens)

    def _openai_compatible(self, url: str, key: str, prompt: str,
                           system: str | None, max_tokens: int) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(url, json={
                "model": self.model, "messages": messages, "max_tokens": max_tokens,
            }, headers={"Authorization": f"Bearer {key}"})
            resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]
