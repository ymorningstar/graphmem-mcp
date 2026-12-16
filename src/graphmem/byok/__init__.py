"""BYOK multi-provider gateway: catalog, encrypted vault, routing, discovery."""

from __future__ import annotations

from .catalog import PROVIDERS, Provider, catalog_size, get_provider
from .gateway import (
    CircuitBreaker,
    Gateway,
    GatewayResult,
    GatewayUnavailable,
    UsageLedger,
    parse_chain,
)
from .transport import ChatReply, Discovery, HttpError, chat, discover_models
from .vault import Vault, VaultError

__version__ = "0.2.1"

__all__ = [
    "PROVIDERS",
    "ChatReply",
    "CircuitBreaker",
    "Discovery",
    "Gateway",
    "GatewayResult",
    "GatewayUnavailable",
    "HttpError",
    "Provider",
    "UsageLedger",
    "Vault",
    "VaultError",
    "catalog_size",
    "chat",
    "discover_models",
    "get_provider",
    "parse_chain",
]
