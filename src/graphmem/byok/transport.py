"""Real HTTP transports for the supported provider families.

Supported wire protocols: OpenAI Chat Completions, Anthropic Messages, Google
Gemini generateContent, Ollama chat, and Pollinations (OpenAI-compatible).
Every error message is scrubbed of credentials and query strings.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .catalog import Provider

USER_AGENT = "graphmem-byok/0.2.1"
DEFAULT_TIMEOUT = 20.0


class HttpError(RuntimeError):
    def __init__(self, status: int, detail: str, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status
        self.detail = detail
        self.retry_after = retry_after


@dataclass(frozen=True)
class ChatReply:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass(frozen=True)
class Discovery:
    provider: str
    models: tuple[str, ...]
    source: str  # live | curated | manual | unavailable
    error: str | None = None


def _redact_url(url: str) -> str:
    base = url.split("?", 1)[0]
    return base


def request_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Any:
    data = None
    all_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        all_headers["Content-Type"] = "application/json"
    if headers:
        all_headers.update(headers)
    request = urllib.request.Request(url, data=data, headers=all_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        retry_after = None
        raw_retry = exc.headers.get("Retry-After") if exc.headers else None
        if raw_retry:
            try:
                retry_after = float(raw_retry)
            except ValueError:
                retry_after = None
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except OSError:
            pass
        raise HttpError(exc.code, detail or _redact_url(url), retry_after) from None
    except urllib.error.URLError as exc:
        raise HttpError(0, f"network_error: {exc.reason}") from None
    except TimeoutError:
        raise HttpError(0, "network_error: timeout") from None
    if not body:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HttpError(0, "invalid_json_response") from None


def _base(provider: Provider, override: str | None) -> str:
    base = (override or provider.base_url).rstrip("/")
    if not base:
        raise HttpError(0, f"provider {provider.id} needs --base-url")
    if "{resource}" in base:
        resource = os.environ.get("AZURE_OPENAI_RESOURCE", "")
        if not resource:
            raise HttpError(0, "azure-openai needs AZURE_OPENAI_RESOURCE")
        base = base.replace("{resource}", resource)
    if "{account_id}" in base:
        account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        if not account:
            raise HttpError(0, "cloudflare-workers-ai needs CLOUDFLARE_ACCOUNT_ID")
        base = base.replace("{account_id}", account)
    return base


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"} if key else {}


def chat(
    provider: Provider,
    key: str,
    base_url: str | None,
    model: str,
    prompt: str,
    *,
    max_tokens: int = 512,
    temperature: float = 0.2,
    timeout: float = DEFAULT_TIMEOUT,
) -> ChatReply:
    """Run one real completion over the provider's native protocol."""
    base = _base(provider, base_url)
    if provider.family == "anthropic":
        data = request_json(
            f"{base}/messages",
            method="POST",
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            payload={
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=timeout,
        )
        blocks = data.get("content") if isinstance(data, dict) else None
        text = "".join(
            block.get("text", "")
            for block in (blocks or [])
            if isinstance(block, dict) and block.get("type") == "text"
        )
        usage = data.get("usage", {}) if isinstance(data, dict) else {}
        return ChatReply(
            text=text,
            tokens_in=int(usage.get("input_tokens", 0) or 0),
            tokens_out=int(usage.get("output_tokens", 0) or 0),
        )
    if provider.family == "gemini":
        data = request_json(
            f"{base}/models/{model}:generateContent?key={key}",
            method="POST",
            headers={"Content-Type": "application/json"},
            payload={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
            },
            timeout=timeout,
        )
        candidates = data.get("candidates") if isinstance(data, dict) else None
        parts: list[dict[str, Any]] = []
        if candidates:
            parts = (candidates[0].get("content", {}) or {}).get("parts", []) or []
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        usage = data.get("usageMetadata", {}) if isinstance(data, dict) else {}
        return ChatReply(
            text=text,
            tokens_in=int(usage.get("promptTokenCount", 0) or 0),
            tokens_out=int(usage.get("candidatesTokenCount", 0) or 0),
        )
    if provider.family == "ollama":
        data = request_json(
            f"{base}/api/chat",
            method="POST",
            headers={"Content-Type": "application/json"},
            payload={
                "model": model,
                "stream": False,
                "messages": [{"role": "user", "content": prompt}],
                "options": {"temperature": temperature},
            },
            timeout=timeout,
        )
        message = data.get("message", {}) if isinstance(data, dict) else {}
        return ChatReply(
            text=str(message.get("content", "")),
            tokens_in=int(data.get("prompt_eval_count", 0) or 0) if isinstance(data, dict) else 0,
            tokens_out=int(data.get("eval_count", 0) or 0) if isinstance(data, dict) else 0,
        )
    # OpenAI-compatible families (including Pollinations and local servers).
    data = request_json(
        f"{base}/chat/completions",
        method="POST",
        headers={**_bearer(key), "Content-Type": "application/json"},
        payload={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
        timeout=timeout,
    )
    choices = data.get("choices") if isinstance(data, dict) else None
    text = ""
    if choices:
        text = str((choices[0].get("message", {}) or {}).get("content", ""))
    usage = data.get("usage", {}) if isinstance(data, dict) else {}
    return ChatReply(
        text=text,
        tokens_in=int(usage.get("prompt_tokens", 0) or 0),
        tokens_out=int(usage.get("completion_tokens", 0) or 0),
    )


def discover_models(
    provider: Provider, key: str, base_url: str | None = None, *, timeout: float = DEFAULT_TIMEOUT
) -> Discovery:
    """List live models; fall back to the curated list if the endpoint is missing."""
    try:
        if provider.family == "ollama":
            base = _base(provider, base_url)
            data = request_json(f"{base}/api/tags", timeout=timeout)
            names = [row.get("name") for row in (data or {}).get("models", [])]
        elif provider.family == "gemini":
            base = _base(provider, base_url)
            data = request_json(f"{base}/models?key={key}", timeout=timeout)
            names = [
                str(row.get("name", "")).removeprefix("models/")
                for row in (data or {}).get("models", [])
            ]
        elif provider.family == "anthropic":
            base = _base(provider, base_url)
            data = request_json(
                f"{base}/models",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                timeout=timeout,
            )
            names = [row.get("id") for row in (data or {}).get("data", [])]
        elif provider.id == "pollinations":
            data = request_json("https://text.pollinations.ai/models", timeout=timeout)
            rows = data if isinstance(data, list) else (data or {}).get("models", [])
            names = [
                row.get("name") if isinstance(row, dict) else str(row) for row in rows
            ]
        else:
            base = _base(provider, base_url)
            data = request_json(
                f"{base}/models", headers=_bearer(key), timeout=timeout
            )
            rows = data.get("data", []) if isinstance(data, dict) else []
            names = [row.get("id") for row in rows if isinstance(row, dict)]
        live = tuple(sorted({str(name) for name in names if name}))
    except (HttpError, KeyError, TypeError, ValueError) as exc:
        curated = provider.models
        source = "curated" if curated else "unavailable"
        return Discovery(provider.id, curated, source, str(exc))
    if not live:
        curated = provider.models
        return Discovery(
            provider.id, curated, "curated" if curated else "unavailable",
            "endpoint returned no models",
        )
    return Discovery(provider.id, live, "live")
