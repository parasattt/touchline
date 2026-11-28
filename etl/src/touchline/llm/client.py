"""Provider-agnostic server-side LLM HTTP clients (Gemini, OpenAI, Anthropic).

Keys are passed exclusively via HTTP headers (never in URL query strings, logs, or
exception text) and are read strictly from environment-backed ``Settings``.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Protocol

import httpx

from touchline.config import Settings

logger = logging.getLogger(__name__)


class LlmTransportError(RuntimeError):
    """Raised when an upstream LLM provider call fails after retries."""


class LlmClient(Protocol):
    """Swappable server-side LLM client interface."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    @property
    def is_configured(self) -> bool: ...

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        repair_turns: list[tuple[str, str]] | None = None,
    ) -> str: ...

    def close(self) -> None: ...


class _BaseHttpLlmClient:
    def __init__(
        self,
        *,
        provider: str,
        model: str,
        api_key: str | None,
        timeout_s: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        self._provider = provider
        self._model = model
        self._api_key = api_key
        self._max_retries = max_retries
        self._http = httpx.Client(timeout=timeout_s)

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def close(self) -> None:
        self._http.close()

    def _post_json(
        self, url: str, *, headers: dict[str, str], body: dict[str, Any]
    ) -> dict[str, Any]:
        last_err: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                resp = self._http.post(url, headers=headers, json=body)
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < self._max_retries:
                    time.sleep(1.5 * (2**attempt))
                    continue
                if resp.status_code >= 400:
                    raise LlmTransportError(
                        f"{self._provider} HTTP {resp.status_code} for model {self._model}"
                    )
                data = resp.json()
                if not isinstance(data, dict):
                    raise LlmTransportError(f"{self._provider} returned non-object JSON payload")
                return data
            except httpx.HTTPError as exc:
                last_err = exc
                if attempt < self._max_retries:
                    time.sleep(1.5 * (2**attempt))
                    continue
        raise LlmTransportError(
            f"{self._provider} request failed for model {self._model}: {type(last_err).__name__}"
        )


class GeminiLlmClient(_BaseHttpLlmClient):
    """Google Gemini Generative Language REST adapter (``x-goog-api-key`` header)."""

    DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        *,
        model: str = "gemini-2.5-flash",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        super().__init__(provider="gemini", model=model, api_key=api_key, timeout_s=timeout_s)
        self._base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        repair_turns: list[tuple[str, str]] | None = None,
    ) -> str:
        if not self._api_key:
            raise LlmTransportError("LLM_API_KEY is not configured for Gemini")

        contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": user_prompt}]}]
        if repair_turns:
            for prev_assistant, feedback in repair_turns:
                contents.append({"role": "model", "parts": [{"text": prev_assistant}]})
                contents.append({"role": "user", "parts": [{"text": feedback}]})

        url = f"{self._base_url}/models/{self._model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        data = self._post_json(url, headers=headers, body=body)
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise LlmTransportError("Gemini response contained no candidates")
        parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
        texts = [str(p.get("text", "")) for p in parts if isinstance(p, dict) and p.get("text")]
        if not texts:
            raise LlmTransportError("Gemini response contained empty text parts")
        return "\n".join(texts)


class OpenAiLlmClient(_BaseHttpLlmClient):
    """OpenAI & OpenAI-compatible Chat Completions JSON adapter."""

    DEFAULT_BASE_URL = "https://api.openai.com/v1"

    def __init__(
        self,
        *,
        model: str = "gpt-4o-mini",
        api_key: str | None = None,
        base_url: str | None = None,
        provider: str = "openai",
        timeout_s: float = 30.0,
    ) -> None:
        super().__init__(provider=provider, model=model, api_key=api_key, timeout_s=timeout_s)
        self._base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        repair_turns: list[tuple[str, str]] | None = None,
    ) -> str:
        if not self._api_key:
            raise LlmTransportError(f"LLM_API_KEY is not configured for {self._provider}")

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        if repair_turns:
            for prev_assistant, feedback in repair_turns:
                messages.append({"role": "assistant", "content": prev_assistant})
                messages.append({"role": "user", "content": feedback})

        url = f"{self._base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        body: dict[str, Any] = {
            "model": self._model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        data = self._post_json(url, headers=headers, body=body)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LlmTransportError(f"{self._provider} response contained no choices")
        content = ((choices[0] or {}).get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise LlmTransportError(f"{self._provider} response contained empty content")
        return content


class AnthropicLlmClient(_BaseHttpLlmClient):
    """Anthropic Messages API adapter."""

    DEFAULT_BASE_URL = "https://api.anthropic.com/v1"

    def __init__(
        self,
        *,
        model: str = "claude-haiku-4-5",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        super().__init__(provider="anthropic", model=model, api_key=api_key, timeout_s=timeout_s)
        self._base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        repair_turns: list[tuple[str, str]] | None = None,
    ) -> str:
        if not self._api_key:
            raise LlmTransportError("LLM_API_KEY is not configured for Anthropic")

        messages: list[dict[str, str]] = [{"role": "user", "content": user_prompt}]
        if repair_turns:
            for prev_assistant, feedback in repair_turns:
                messages.append({"role": "assistant", "content": prev_assistant})
                messages.append({"role": "user", "content": feedback})

        url = f"{self._base_url}/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
        }
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": 1024,
            "temperature": 0.2,
            "system": system_prompt,
            "messages": messages,
        }
        data = self._post_json(url, headers=headers, body=body)
        blocks = data.get("content")
        if not isinstance(blocks, list) or not blocks:
            raise LlmTransportError("Anthropic response contained no content blocks")
        texts = [
            str(b.get("text", ""))
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text" and b.get("text")
        ]
        if not texts:
            raise LlmTransportError("Anthropic response contained no text blocks")
        return "\n".join(texts)


def create_llm_client(settings: Settings) -> LlmClient | None:
    """Instantiate the configured server-side LLM client, or ``None`` if key is unset."""
    if not settings.llm_api_key:
        logger.info(
            "LLM_API_KEY is unset (provider=%s, model=%s); using deterministic localized fallback.",
            settings.llm_provider,
            settings.llm_model,
        )
        return None

    provider = settings.llm_provider.strip().lower()
    if provider == "gemini":
        return GeminiLlmClient(
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
        )
    if provider in {"openai", "openai_compatible"}:
        return OpenAiLlmClient(
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            provider=provider,
        )
    if provider == "anthropic":
        return AnthropicLlmClient(
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
        )
    raise ValueError(
        f"Unsupported LLM_PROVIDER={settings.llm_provider!r}. "
        "Supported: 'gemini', 'openai', 'anthropic', 'openai_compatible'."
    )
