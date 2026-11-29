"""Provider-agnostic server-side LLM HTTP clients (Gemini, OpenAI, Anthropic).

Keys are passed exclusively via HTTP headers (never in URL query strings, logs, or
exception text) and are read strictly from environment-backed ``Settings``.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from touchline.config import Settings
from touchline.llm.schemas import build_narrative_json_schema

logger = logging.getLogger(__name__)

_EXPECTED_GEMINI_FLASH = "gemini-3.8-flash"
_EXPECTED_GEMINI_FLASH_LITE = "gemini-3.5-flash-lite"

_GEMINI_VERSION_RE = re.compile(r"^gemini-(\d+)(?:\.(\d+))?(.*)$")
_EXCLUDED_MODEL_TOKENS = (
    "embedding",
    "aqa",
    "imagen",
    "veo",
    "gemma",
    "learnlm",
    "tts",
    "audio",
    "image",
    "video",
    "live",
    "robotics",
    "computer-use",
    "customtools",
    "deep-research",
    "bisheng",
    "thinking-exp",
)


class LlmTransportError(RuntimeError):
    """Raised when an upstream LLM provider call fails after retries."""


class LlmQuotaExhaustedError(LlmTransportError):
    """Raised when the provider reports a hard quota exhaustion (e.g., Free Tier ``limit: 0``)."""


@dataclass(frozen=True)
class LlmUsage:
    """Per-call token accounting and latency metadata reported by the provider."""

    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0


@dataclass(frozen=True)
class ProviderModelInfo:
    """Normalized model entry returned by a provider's live ``list-models`` endpoint."""

    model_id: str
    display_name: str
    supported_methods: tuple[str, ...] = ()
    input_token_limit: int | None = None
    output_token_limit: int | None = None


@dataclass(frozen=True)
class GeminiCandidateSelection:
    """Live-discovered Gemini evaluation candidates across Flash, Flash-Lite, and Pro tiers."""

    flash: str | None
    flash_lite: str | None
    pro: str | None
    skipped_expected: tuple[str, ...]
    all_generate_models: tuple[ProviderModelInfo, ...]

    def ordered_candidates(self) -> list[tuple[str, str]]:
        """Return ``[(tier, model_id), ...]`` preserving Flash-Lite, Flash, Pro order."""
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for tier, mid in (
            ("flash-lite", self.flash_lite),
            ("flash", self.flash),
            ("pro", self.pro),
        ):
            if mid and mid not in seen:
                out.append((tier, mid))
                seen.add(mid)
        return out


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


def _parse_gemini_rank(model_id: str) -> tuple[int, int, int, int, str] | None:
    """Return sortable rank tuple ``(major, minor, stability, non_dated, model_id)`` or ``None``."""
    lower = model_id.lower()
    if any(tok in lower for tok in _EXCLUDED_MODEL_TOKENS):
        return None
    m = _GEMINI_VERSION_RE.match(lower)
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    suffix = m.group(3) or ""
    # Prefer stable releases over -preview / -exp, and canonical aliases over dated snapshots
    is_stable = 0 if ("preview" in suffix or "exp" in suffix) else 1
    is_non_dated = 0 if re.search(r"-\d{2,4}", suffix) else 1
    return (major, minor, is_stable, is_non_dated, lower)


def select_gemini_eval_candidates(
    models: Sequence[ProviderModelInfo],
) -> GeminiCandidateSelection:
    """Select newest Flash, newest Flash-Lite, and strongest Pro from live listed Gemini models.

    Never invents or guesses unlisted model IDs; reports any missing expected candidate
    explicitly in ``skipped_expected``.
    """
    gen_models = [
        m for m in models if (not m.supported_methods) or ("generateContent" in m.supported_methods)
    ]
    listed_ids = {m.model_id for m in gen_models}

    flash_pool: list[tuple[tuple[int, int, int, int, str], str]] = []
    lite_pool: list[tuple[tuple[int, int, int, int, str], str]] = []
    pro_pool: list[tuple[tuple[int, int, int, int, str], str]] = []

    for m in gen_models:
        rank = _parse_gemini_rank(m.model_id)
        if rank is None:
            continue
        low = m.model_id.lower()
        if "flash-lite" in low:
            lite_pool.append((rank, m.model_id))
        elif "flash" in low and "8b" not in low:
            flash_pool.append((rank, m.model_id))
        elif "pro" in low:
            pro_pool.append((rank, m.model_id))

    flash_best = max(flash_pool, key=lambda item: item[0])[1] if flash_pool else None
    lite_best = max(lite_pool, key=lambda item: item[0])[1] if lite_pool else None
    pro_best = max(pro_pool, key=lambda item: item[0])[1] if pro_pool else None

    skipped: list[str] = []
    if _EXPECTED_GEMINI_FLASH not in listed_ids:
        skipped.append(_EXPECTED_GEMINI_FLASH)
    if _EXPECTED_GEMINI_FLASH_LITE not in listed_ids:
        skipped.append(_EXPECTED_GEMINI_FLASH_LITE)
    if flash_best is None:
        skipped.append("flash-tier (none listed)")
    if lite_best is None:
        skipped.append("flash-lite-tier (none listed)")
    if pro_best is None:
        skipped.append("pro-tier (none listed)")

    return GeminiCandidateSelection(
        flash=flash_best,
        flash_lite=lite_best,
        pro=pro_best,
        skipped_expected=tuple(skipped),
        all_generate_models=tuple(sorted(gen_models, key=lambda x: x.model_id)),
    )


class _BaseHttpLlmClient:
    supports_response_schema: bool = True

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        api_key: str | None,
        timeout_s: float = 45.0,
        max_retries: int = 2,
        temperature: float = 0.1,
    ) -> None:
        self._provider = provider
        self._model = model
        self._api_key = api_key
        self._max_retries = max_retries
        self._temperature = temperature
        self._http = httpx.Client(timeout=timeout_s)
        self.last_usage: LlmUsage = LlmUsage()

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

    def _get_json(
        self,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        last_err: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                resp = self._http.get(url, headers=headers, params=params)
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < self._max_retries:
                    time.sleep(1.5 * (2**attempt))
                    continue
                if resp.status_code >= 400:
                    raise LlmTransportError(
                        f"{self._provider} GET HTTP {resp.status_code} ({url.split('?')[0]})"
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
        raise LlmTransportError(f"{self._provider} GET failed: {type(last_err).__name__}")

    @staticmethod
    def _parse_error_details(resp: httpx.Response) -> tuple[str, bool, float | None]:
        """Extract ``(message, is_hard_quota_exhausted, retry_delay_seconds)`` from HTTP errors."""
        try:
            body = resp.json()
        except ValueError:
            return resp.text[:300], False, None

        msg = ""
        is_hard_quota = False
        retry_delay_s: float | None = None

        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                msg = str(err.get("message") or "")
                details = err.get("details")
                if isinstance(details, list):
                    for d in details:
                        if not isinstance(d, dict):
                            continue
                        dtype = str(d.get("@type") or "")
                        if "QuotaFailure" in dtype and isinstance(d.get("violations"), list):
                            for v in d["violations"]:
                                if not isinstance(v, dict):
                                    continue
                                qid = str(v.get("quotaId") or "").lower()
                                qval = str(v.get("quotaValue") or "").strip()
                                desc = str(v.get("description") or "").lower()
                                if qval == "0" or "perday" in qid or "requests per day" in desc:
                                    is_hard_quota = True
                        if "RetryInfo" in dtype and isinstance(d.get("retryDelay"), str):
                            raw_d = d["retryDelay"].strip().rstrip("s")
                            with contextlib.suppress(ValueError):
                                retry_delay_s = float(raw_d)

        low_msg = msg.lower()
        if "limit: 0" in low_msg or "requests per day" in low_msg or "perday" in low_msg:
            is_hard_quota = True
        if retry_delay_s is None:
            retry_after = resp.headers.get("retry-after")
            if retry_after:
                with contextlib.suppress(ValueError):
                    retry_delay_s = float(retry_after)
        if retry_delay_s is None:
            m = re.search(r"retry\s+in\s+([0-9]+(?:\.[0-9]+)?)s", msg, re.IGNORECASE)
            if m:
                retry_delay_s = float(m.group(1))
        if retry_delay_s is not None and retry_delay_s > 120.0:
            is_hard_quota = True

        return (msg or resp.text)[:300], is_hard_quota, retry_delay_s

    def _post_json(
        self, url: str, *, headers: dict[str, str], body: dict[str, Any]
    ) -> dict[str, Any]:
        last_err: Exception | None = None
        max_429_retries = max(self._max_retries, 4)
        for attempt in range(max_429_retries + 1):
            try:
                resp = self._http.post(url, headers=headers, json=body)
                if resp.status_code == 429:
                    err_msg, is_hard_quota, retry_s = self._parse_error_details(resp)
                    if is_hard_quota:
                        raise LlmQuotaExhaustedError(
                            f"{self._provider} HTTP 429 quota exhausted for {self._model}: "
                            f"{err_msg[:200]}"
                        )
                    if attempt < max_429_retries:
                        wait_s = min(
                            65.0, max(2.0, (retry_s + 1.5) if retry_s else 5.0 * (attempt + 1))
                        )
                        logger.info(
                            "Transient HTTP 429 for %s (attempt %d/%d); sleeping %.1fs.",
                            self._model,
                            attempt + 1,
                            max_429_retries,
                            wait_s,
                        )
                        time.sleep(wait_s)
                        continue
                    raise LlmTransportError(
                        f"{self._provider} HTTP 429 for model {self._model}: {err_msg[:200]}"
                    )
                if resp.status_code in {500, 502, 503, 504} and attempt < max_429_retries:
                    wait_5xx = min(16.0, 2.0 * (2**attempt))
                    logger.info(
                        "Transient HTTP %d for %s (attempt %d/%d); sleeping %.1fs before retry.",
                        resp.status_code,
                        self._model,
                        attempt + 1,
                        max_429_retries,
                        wait_5xx,
                    )
                    time.sleep(wait_5xx)
                    continue
                if resp.status_code >= 400:
                    err_msg, _, _ = self._parse_error_details(resp)
                    raise LlmTransportError(
                        f"{self._provider} HTTP {resp.status_code} for model {self._model}: "
                        f"{err_msg[:200]}"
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
                break
        raise LlmTransportError(
            f"{self._provider} request failed for model {self._model}: {type(last_err).__name__}"
        )


class GeminiLlmClient(_BaseHttpLlmClient):
    """Google Gemini Generative Language REST adapter (``x-goog-api-key`` header)."""

    DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        *,
        model: str = "gemini-3.5-flash-lite",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = 45.0,
        temperature: float = 0.1,
    ) -> None:
        super().__init__(
            provider="gemini",
            model=model,
            api_key=api_key,
            timeout_s=timeout_s,
            temperature=temperature,
        )
        self._base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")

    def list_models(self) -> list[ProviderModelInfo]:
        """List all models available to the configured ``LLM_API_KEY`` via ``GET /models``."""
        if not self._api_key:
            raise LlmTransportError("LLM_API_KEY is not configured for Gemini list_models")

        url = f"{self._base_url}/models"
        headers = {"x-goog-api-key": self._api_key}
        out: list[ProviderModelInfo] = []
        page_token: str | None = None
        seen_tokens: set[str] = set()

        while True:
            params: dict[str, Any] = {"pageSize": 200}
            if page_token:
                params["pageToken"] = page_token
            data = self._get_json(url, headers=headers, params=params)
            raw_models = data.get("models")
            if isinstance(raw_models, list):
                for item in raw_models:
                    if not isinstance(item, dict):
                        continue
                    raw_name = str(item.get("name") or "")
                    model_id = (
                        raw_name[len("models/") :] if raw_name.startswith("models/") else raw_name
                    )
                    if not model_id:
                        continue
                    methods = tuple(
                        str(m)
                        for m in (item.get("supportedGenerationMethods") or [])
                        if isinstance(m, str)
                    )
                    in_lim = item.get("inputTokenLimit")
                    out_lim = item.get("outputTokenLimit")
                    out.append(
                        ProviderModelInfo(
                            model_id=model_id,
                            display_name=str(item.get("displayName") or model_id),
                            supported_methods=methods,
                            input_token_limit=int(in_lim) if isinstance(in_lim, int) else None,
                            output_token_limit=int(out_lim) if isinstance(out_lim, int) else None,
                        )
                    )
            next_token = data.get("nextPageToken")
            if isinstance(next_token, str) and next_token and next_token not in seen_tokens:
                seen_tokens.add(next_token)
                page_token = next_token
            else:
                break
        return out

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        repair_turns: list[tuple[str, str]] | None = None,
        response_schema: dict[str, Any] | None = None,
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
        schema = response_schema if response_schema is not None else build_narrative_json_schema()
        gen_cfg: dict[str, Any] = {
            "temperature": self._temperature,
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
        }
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": gen_cfg,
        }
        t0 = time.perf_counter()
        data = self._post_json(url, headers=headers, body=body)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        usage_meta = data.get("usageMetadata")
        if isinstance(usage_meta, dict):
            in_tok = int(usage_meta.get("promptTokenCount") or 0)
            cand_tok = int(usage_meta.get("candidatesTokenCount") or 0)
            think_tok = int(usage_meta.get("thoughtsTokenCount") or 0)
            out_tok = cand_tok + think_tok
            tot_tok = int(usage_meta.get("totalTokenCount") or (in_tok + out_tok))
            self.last_usage = LlmUsage(
                input_tokens=in_tok,
                output_tokens=out_tok,
                thinking_tokens=think_tok,
                total_tokens=tot_tok,
                latency_ms=elapsed_ms,
            )
        else:
            self.last_usage = LlmUsage(latency_ms=elapsed_ms)

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise LlmTransportError("Gemini response contained no candidates")
        parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
        texts = [
            str(p.get("text", ""))
            for p in parts
            if isinstance(p, dict) and p.get("text") and not p.get("thought")
        ]
        if not texts:
            texts = [str(p.get("text", "")) for p in parts if isinstance(p, dict) and p.get("text")]
        if not texts:
            raise LlmTransportError("Gemini response contained empty text parts")
        return "\n".join(texts)


class OpenAiLlmClient(_BaseHttpLlmClient):
    """OpenAI & OpenAI-compatible Chat Completions structured JSON adapter."""

    DEFAULT_BASE_URL = "https://api.openai.com/v1"

    def __init__(
        self,
        *,
        model: str = "gpt-4o-mini",
        api_key: str | None = None,
        base_url: str | None = None,
        provider: str = "openai",
        timeout_s: float = 45.0,
        temperature: float = 0.1,
    ) -> None:
        super().__init__(
            provider=provider,
            model=model,
            api_key=api_key,
            timeout_s=timeout_s,
            temperature=temperature,
        )
        self._base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")

    def list_models(self) -> list[ProviderModelInfo]:
        """List models visible to the configured OpenAI-compatible API key."""
        if not self._api_key:
            raise LlmTransportError(f"LLM_API_KEY is not configured for {self._provider}")
        url = f"{self._base_url}/models"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        data = self._get_json(url, headers=headers)
        raw = data.get("data")
        if not isinstance(raw, list):
            return []
        return [
            ProviderModelInfo(model_id=str(m["id"]), display_name=str(m["id"]))
            for m in raw
            if isinstance(m, dict) and m.get("id")
        ]

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        repair_turns: list[tuple[str, str]] | None = None,
        response_schema: dict[str, Any] | None = None,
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
        schema = response_schema if response_schema is not None else build_narrative_json_schema()
        body: dict[str, Any] = {
            "model": self._model,
            "temperature": self._temperature,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "touchline_match_narrative",
                    "strict": True,
                    "schema": schema,
                },
            },
            "messages": messages,
        }
        t0 = time.perf_counter()
        data = self._post_json(url, headers=headers, body=body)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        usage = data.get("usage")
        if isinstance(usage, dict):
            in_tok = int(usage.get("prompt_tokens") or 0)
            out_tok = int(usage.get("completion_tokens") or 0)
            tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
            self.last_usage = LlmUsage(
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                latency_ms=elapsed_ms,
            )
        else:
            self.last_usage = LlmUsage(latency_ms=elapsed_ms)

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LlmTransportError(f"{self._provider} response contained no choices")
        content = ((choices[0] or {}).get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise LlmTransportError(f"{self._provider} response contained empty content")
        return content


class AnthropicLlmClient(_BaseHttpLlmClient):
    """Anthropic Messages API structured-output adapter."""

    DEFAULT_BASE_URL = "https://api.anthropic.com/v1"

    def __init__(
        self,
        *,
        model: str = "claude-haiku-4-5",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = 45.0,
        temperature: float = 0.1,
    ) -> None:
        super().__init__(
            provider="anthropic",
            model=model,
            api_key=api_key,
            timeout_s=timeout_s,
            temperature=temperature,
        )
        self._base_url = (base_url or self.DEFAULT_BASE_URL).rstrip("/")

    def list_models(self) -> list[ProviderModelInfo]:
        """List models visible to the configured Anthropic API key."""
        if not self._api_key:
            raise LlmTransportError("LLM_API_KEY is not configured for Anthropic")
        url = f"{self._base_url}/models"
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
        }
        data = self._get_json(url, headers=headers)
        raw = data.get("data")
        if not isinstance(raw, list):
            return []
        return [
            ProviderModelInfo(
                model_id=str(m["id"]),
                display_name=str(m.get("display_name") or m["id"]),
            )
            for m in raw
            if isinstance(m, dict) and m.get("id")
        ]

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        repair_turns: list[tuple[str, str]] | None = None,
        response_schema: dict[str, Any] | None = None,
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
        schema = response_schema if response_schema is not None else build_narrative_json_schema()
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": 1024,
            "temperature": self._temperature,
            "system": system_prompt,
            "messages": messages,
            "tools": [
                {
                    "name": "emit_prediction",
                    "description": "Emit the validated football match prediction JSON object.",
                    "input_schema": schema,
                }
            ],
            "tool_choice": {"type": "tool", "name": "emit_prediction"},
        }
        t0 = time.perf_counter()
        data = self._post_json(url, headers=headers, body=body)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        usage = data.get("usage")
        if isinstance(usage, dict):
            in_tok = int(usage.get("input_tokens") or 0)
            out_tok = int(usage.get("output_tokens") or 0)
            self.last_usage = LlmUsage(
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=in_tok + out_tok,
                latency_ms=elapsed_ms,
            )
        else:
            self.last_usage = LlmUsage(latency_ms=elapsed_ms)

        blocks = data.get("content")
        if not isinstance(blocks, list) or not blocks:
            raise LlmTransportError("Anthropic response contained no content blocks")
        for b in blocks:
            if (
                isinstance(b, dict)
                and b.get("type") == "tool_use"
                and isinstance(b.get("input"), dict)
            ):
                return json.dumps(b["input"], ensure_ascii=False)
        texts = [
            str(b.get("text", ""))
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text" and b.get("text")
        ]
        if not texts:
            raise LlmTransportError("Anthropic response contained no structured or text blocks")
        return "\n".join(texts)


def create_llm_client(
    settings: Settings,
    *,
    model_override: str | None = None,
    temperature: float = 0.1,
) -> LlmClient | None:
    """Instantiate the configured server-side LLM client, or ``None`` if key is unset."""
    if not settings.llm_api_key:
        logger.info(
            "LLM_API_KEY is unset (provider=%s, model=%s); using deterministic localized fallback.",
            settings.llm_provider,
            model_override or settings.llm_model,
        )
        return None

    model = model_override or settings.llm_model
    provider = settings.llm_provider.strip().lower()
    if provider == "gemini":
        return GeminiLlmClient(
            model=model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            temperature=temperature,
        )
    if provider in {"openai", "openai_compatible"}:
        return OpenAiLlmClient(
            model=model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            provider=provider,
            temperature=temperature,
        )
    if provider == "anthropic":
        return AnthropicLlmClient(
            model=model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            temperature=temperature,
        )
    raise ValueError(
        f"Unsupported LLM_PROVIDER={settings.llm_provider!r}. "
        "Supported: 'gemini', 'openai', 'anthropic', 'openai_compatible'."
    )
