"""Tests for the BYOK gateway: vault, discovery, fallback, breaker, ledger."""

from __future__ import annotations

import json

import pytest

from graphmem.byok.catalog import PROVIDERS, catalog_size, get_provider
from graphmem.byok.gateway import (
    CircuitBreaker,
    Gateway,
    GatewayUnavailable,
    UsageLedger,
)
from graphmem.byok.transport import ChatReply, HttpError, discover_models
from graphmem.byok.vault import Vault

SECRET_A = "sk-first-provider-secret"
SECRET_B = "sk-second-provider-secret"


def make_vault(tmp_path) -> Vault:
    return Vault(tmp_path / "vault.json", tmp_path / "vault.key")


def test_catalog_has_at_least_64_unique_providers():
    assert catalog_size() >= 64
    ids = [provider.id for provider in PROVIDERS]
    assert len(ids) == len(set(ids))
    assert {provider.family for provider in PROVIDERS} >= {
        "openai",
        "anthropic",
        "gemini",
        "ollama",
        "pollinations",
    }


def test_vault_never_stores_plaintext_and_masks_listings(tmp_path):
    vault = make_vault(tmp_path)
    vault.put("groq", SECRET_A, base_url="https://example.invalid/v1")
    raw = (tmp_path / "vault.json").read_bytes()
    assert SECRET_A.encode() not in raw
    assert SECRET_A not in json.dumps(vault.entries())
    assert vault.secrets_for("groq") == [SECRET_A]
    assert vault.base_url_for("groq") == "https://example.invalid/v1"

    reopened = Vault(tmp_path / "vault.json", tmp_path / "vault.key")
    assert reopened.secrets_for("groq") == [SECRET_A]
    assert reopened.remove("groq") == 1
    assert reopened.secrets_for("groq") == []


def test_key_rotation_keeps_newest_first(tmp_path):
    vault = make_vault(tmp_path)
    vault.put("openai", SECRET_A)
    vault.put("openai", SECRET_B)
    assert vault.secrets_for("openai") == [SECRET_B, SECRET_A]


def test_discovery_falls_back_to_curated_models(monkeypatch):
    def boom(*_args, **_kwargs):
        raise HttpError(404, "no /models endpoint")

    monkeypatch.setattr("graphmem.byok.transport.request_json", boom)
    provider = get_provider("groq")
    found = discover_models(provider, "key")
    assert found.source == "curated"
    assert found.models == provider.models
    assert "404" in (found.error or "")


def test_discovery_reads_live_openai_model_list(monkeypatch):
    def fake(url, **_kwargs):
        assert url.endswith("/models")
        return {"data": [{"id": "model-b"}, {"id": "model-a"}]}

    monkeypatch.setattr("graphmem.byok.transport.request_json", fake)
    found = discover_models(get_provider("groq"), "key")
    assert found.source == "live"
    assert found.models == ("model-a", "model-b")


def test_failed_provider_falls_back_to_the_next_one(tmp_path):
    vault = make_vault(tmp_path)
    vault.put("openai", SECRET_A)
    vault.put("anthropic", SECRET_B)
    calls: list[str] = []

    def fake_chat(provider, key, base_url, model, prompt, **_kwargs):
        calls.append(provider.id)
        if provider.id == "openai":
            raise HttpError(500, "upstream exploded")
        assert key == SECRET_B
        return ChatReply("second provider answered", 11, 5)

    ledger = UsageLedger(tmp_path / "usage.jsonl")
    gateway = Gateway(vault=vault, ledger=ledger, retries=0, chat_fn=fake_chat)
    result = gateway.generate(
        "hello", "openai:gpt-4o-mini,anthropic:claude-haiku-4-5"
    )

    assert calls == ["openai", "anthropic"]
    assert result.offline is False
    assert result.provider == "anthropic"
    assert result.text == "second provider answered"
    assert result.attempts[0]["status"] == 500
    recorded = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")
    assert '"status":"ok"' in recorded
    assert SECRET_A not in recorded and SECRET_B not in recorded


def test_retry_after_backoff_then_success(tmp_path):
    vault = make_vault(tmp_path)
    vault.put("groq", SECRET_A)
    responses = [HttpError(429, "slow down", retry_after=1.0), ChatReply("eventually", 3, 2)]
    sleeps: list[float] = []

    def fake_chat(*_args, **_kwargs):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    gateway = Gateway(
        vault=vault,
        ledger=UsageLedger(tmp_path / "usage.jsonl"),
        retries=1,
        base_delay=0.5,
        chat_fn=fake_chat,
        sleep=lambda seconds: sleeps.append(seconds),
    )
    result = gateway.generate("hello", "groq:llama-3.3-70b-versatile")

    assert result.offline is False
    assert result.text == "eventually"
    assert len(sleeps) == 1
    assert 0.5 <= sleeps[0] <= 8.0
    assert result.attempts[0]["status"] == 429


def test_circuit_breaker_opens_then_half_opens():
    now = {"t": 0.0}
    breaker = CircuitBreaker(threshold=2, cooldown=10.0, clock=lambda: now["t"])
    breaker.record_failure("groq:m")
    assert breaker.allow("groq:m")
    breaker.record_failure("groq:m")
    assert breaker.state("groq:m") == "open"
    assert not breaker.allow("groq:m")
    now["t"] = 10.0
    assert breaker.state("groq:m") == "half-open"
    assert breaker.allow("groq:m")
    breaker.record_success("groq:m")
    assert breaker.state("groq:m") == "closed"


def test_offline_fallback_is_explicit(tmp_path):
    gateway = Gateway(
        vault=make_vault(tmp_path),
        ledger=UsageLedger(tmp_path / "usage.jsonl"),
        retries=0,
    )
    result = gateway.generate("hello", "openai:gpt-4o-mini")
    assert result.offline is True
    assert result.provider == "offline"
    assert result.text.startswith("[offline]")
    with pytest.raises(GatewayUnavailable):
        gateway.generate("hello", "openai:gpt-4o-mini", offline_fallback=False)


def test_environment_key_drives_real_inference_path(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "env-only-secret")
    seen: list[tuple[str, str]] = []

    def fake_chat(provider, key, base_url, model, prompt, **_kwargs):
        seen.append((provider.id, key))
        return ChatReply("env key worked", 1, 1)

    gateway = Gateway(
        vault=make_vault(tmp_path),
        ledger=UsageLedger(tmp_path / "usage.jsonl"),
        retries=0,
        chat_fn=fake_chat,
    )
    result = gateway.generate("hello", "groq:llama-3.3-70b-versatile")
    assert seen == [("groq", "env-only-secret")]
    assert result.offline is False
    ledger = (tmp_path / "usage.jsonl").read_text(encoding="utf-8")
    assert "env-only-secret" not in ledger
    assert "env:GROQ_API_KEY" in ledger
