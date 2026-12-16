"""Fallback router: ordered provider:model chains, circuit breaker, backoff.

A configured key always drives a real HTTP completion through
:mod:`graphmem.byok.transport`. When no configured provider answers, the gateway
returns an explicitly offline result instead of pretending a model replied.
"""

from __future__ import annotations

import json
import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import Provider, get_provider
from .transport import ChatReply, HttpError
from .vault import Vault

OFFLINE_TEXT = "[offline] no configured provider answered; deterministic fallback, not model output"
RETRY_STATUSES = frozenset({0, 429, 500, 502, 503, 504})


class GatewayUnavailable(RuntimeError):
    """Raised when every chain entry failed and offline fallback is disabled."""


@dataclass(frozen=True)
class ChainEntry:
    provider: Provider
    model: str


@dataclass(frozen=True)
class BreakerState:
    failures: int = 0
    opened_at: float | None = None
    half_open: bool = False


class CircuitBreaker:
    """closed -> open after N failures; open -> half-open after the cooldown."""

    def __init__(
        self,
        threshold: int = 3,
        cooldown: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold = threshold
        self.cooldown = cooldown
        self.clock = clock
        self._states: dict[str, BreakerState] = {}

    def _state(self, key: str) -> BreakerState:
        return self._states.get(key, BreakerState())

    def state(self, key: str) -> str:
        state = self._state(key)
        if state.opened_at is None:
            return "closed"
        if self.clock() - state.opened_at >= self.cooldown:
            return "half-open"
        return "open"

    def allow(self, key: str) -> bool:
        state = self._state(key)
        if state.opened_at is None:
            return True
        if self.clock() - state.opened_at < self.cooldown:
            return False
        self._states[key] = BreakerState(failures=state.failures, opened_at=state.opened_at, half_open=True)
        return True

    def record_success(self, key: str) -> None:
        self._states[key] = BreakerState()

    def record_failure(self, key: str) -> None:
        state = self._state(key)
        failures = state.failures + 1
        if state.half_open or failures >= self.threshold:
            self._states[key] = BreakerState(failures=0, opened_at=self.clock())
        else:
            self._states[key] = BreakerState(failures=failures)


@dataclass(frozen=True)
class GatewayResult:
    text: str
    provider: str
    model: str
    offline: bool
    attempts: tuple[dict[str, Any], ...] = ()
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "provider": self.provider,
            "model": self.model,
            "offline": self.offline,
            "attempts": list(self.attempts),
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "latency_ms": self.latency_ms,
        }


def parse_chain(spec: str) -> list[ChainEntry]:
    entries: list[ChainEntry] = []
    for raw in spec.split(","):
        item = raw.strip()
        if not item:
            continue
        provider_id, _, model = item.partition(":")
        provider = get_provider(provider_id.strip())
        model = model.strip() or (provider.models[0] if provider.models else "default")
        entries.append(ChainEntry(provider, model))
    if not entries:
        raise ValueError("empty provider chain")
    return entries


class UsageLedger:
    def __init__(self, path: Path | None = None) -> None:
        env_home = os.environ.get("GRAPHMEM_HOME")
        home = Path(env_home) if env_home else Path.home() / "..graphmem"
        self.path = Path(path) if path is not None else home / "usage.jsonl"

    def record(self, event: dict[str, Any]) -> None:
        event = dict(event)
        event.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, separators=(",", ":"), sort_keys=True) + "\n")

    def tail(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows[-limit:]


@dataclass
class Gateway:
    vault: Vault = field(default_factory=Vault)
    ledger: UsageLedger = field(default_factory=UsageLedger)
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    retries: int = 2
    base_delay: float = 0.5
    max_delay: float = 8.0
    timeout: float = 20.0
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    chat_fn: Callable[..., ChatReply] | None = None

    def _chat(self) -> Callable[..., ChatReply]:
        if self.chat_fn is not None:
            return self.chat_fn
        from . import transport

        return transport.chat

    def _keys_for(self, provider: Provider) -> list[tuple[str, str]]:
        """Return (source, key) pairs. Sources are 'vault' or 'env:NAME'."""
        pairs: list[tuple[str, str]] = [("vault", key) for key in self.vault.secrets_for(provider.id)]
        for name in provider.env:
            value = os.environ.get(name)
            if value and all(value != key for _src, key in pairs):
                pairs.append((f"env:{name}", value))
        if not pairs and not provider.needs_key:
            pairs = [("anonymous", "")]
        return pairs

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        delay = min(self.max_delay, self.base_delay * (2**attempt))
        delay *= 0.5 + random.random()
        if retry_after is not None:
            delay = max(delay, min(self.max_delay, retry_after))
        return delay

    def generate(
        self,
        prompt: str,
        chain: str | list[ChainEntry],
        *,
        max_tokens: int = 512,
        temperature: float = 0.2,
        offline_fallback: bool = True,
    ) -> GatewayResult:
        entries = parse_chain(chain) if isinstance(chain, str) else list(chain)
        attempts: list[dict[str, Any]] = []
        started = self.clock()
        chat = self._chat()
        for entry in entries:
            provider, model = entry.provider, entry.model
            breaker_key = f"{provider.id}:{model}"
            if not self.breaker.allow(breaker_key):
                attempts.append(
                    {"provider": provider.id, "model": model, "status": "circuit_open"}
                )
                continue
            base_url = self.vault.base_url_for(provider.id) or provider.base_url
            keys = self._keys_for(provider)
            if not keys:
                attempts.append(
                    {"provider": provider.id, "model": model, "status": "no_key"}
                )
                continue
            for key_index, (source, key) in enumerate(keys):
                for attempt in range(self.retries + 1):
                    attempt_started = self.clock()
                    try:
                        reply = chat(
                            provider,
                            key,
                            base_url,
                            model,
                            prompt,
                            max_tokens=max_tokens,
                            temperature=temperature,
                            timeout=self.timeout,
                        )
                    except HttpError as exc:
                        elapsed = int((self.clock() - attempt_started) * 1000)
                        attempts.append(
                            {
                                "provider": provider.id,
                                "model": model,
                                "key_index": key_index,
                                "key_source": source,
                                "attempt": attempt,
                                "status": exc.status,
                                "error": exc.detail[:200],
                                "latency_ms": elapsed,
                            }
                        )
                        if exc.status in RETRY_STATUSES and attempt < self.retries:
                            self.sleep(self._backoff(attempt, exc.retry_after))
                            continue
                        self.breaker.record_failure(breaker_key)
                        break
                    except Exception as exc:  # noqa: BLE001 - adapter failures fall through
                        attempts.append(
                            {
                                "provider": provider.id,
                                "model": model,
                                "key_index": key_index,
                                "key_source": source,
                                "status": "error",
                                "error": type(exc).__name__,
                            }
                        )
                        self.breaker.record_failure(breaker_key)
                        break
                    self.breaker.record_success(breaker_key)
                    latency = int((self.clock() - started) * 1000)
                    result = GatewayResult(
                        text=reply.text,
                        provider=provider.id,
                        model=model,
                        offline=False,
                        attempts=tuple(attempts),
                        tokens_in=reply.tokens_in,
                        tokens_out=reply.tokens_out,
                        latency_ms=latency,
                    )
                    self.ledger.record(
                        {
                            "provider": provider.id,
                            "model": model,
                            "status": "ok",
                            "key_source": source,
                            "tokens_in": reply.tokens_in,
                            "tokens_out": reply.tokens_out,
                            "latency_ms": latency,
                            "attempts": len(attempts) + 1,
                        }
                    )
                    return result
        latency = int((self.clock() - started) * 1000)
        self.ledger.record(
            {
                "provider": "offline",
                "model": "-",
                "status": "offline",
                "attempts": len(attempts),
                "latency_ms": latency,
            }
        )
        if not offline_fallback:
            raise GatewayUnavailable(f"all providers failed ({len(attempts)} attempts)")
        return GatewayResult(
            text=OFFLINE_TEXT,
            provider="offline",
            model="-",
            offline=True,
            attempts=tuple(attempts),
            latency_ms=latency,
        )
