"""`byok` command surface shared by the CLIs that ship this gateway."""

from __future__ import annotations

import argparse
import json
import os
from typing import Any

from . import __version__
from .catalog import PROVIDERS, get_provider
from .gateway import Gateway, GatewayUnavailable, UsageLedger
from .transport import discover_models
from .vault import Vault, VaultError

PREFIX = "GRAPHMEM"
HOME_ENV = f"{PREFIX}_HOME"
CHAIN_ENV = f"{PREFIX}_CHAIN"


def _vault() -> Vault:
    return Vault()


def _configured(provider_id: str, vault: Vault) -> bool:
    try:
        if vault.configured(provider_id):
            return True
    except VaultError:
        return False
    provider = get_provider(provider_id)
    return any(os.environ.get(name) for name in provider.env)


def _key_for(provider_id: str, vault: Vault) -> str:
    provider = get_provider(provider_id)
    keys = vault.secrets_for(provider_id)
    if keys:
        return keys[0]
    for name in provider.env:
        value = os.environ.get(name)
        if value:
            return value
    return ""


def _default_chain(vault: Vault) -> str:
    env_chain = os.environ.get(CHAIN_ENV)
    if env_chain:
        return env_chain
    entries: list[str] = []
    for provider in PROVIDERS:
        if len(entries) >= 4:
            break
        if provider.models and _configured(provider.id, vault):
            entries.append(f"{provider.id}:{provider.models[0]}")
    return ",".join(entries)


def _cmd_providers(args: argparse.Namespace) -> int:
    vault = _vault()
    rows: list[dict[str, Any]] = []
    for provider in PROVIDERS:
        if args.free and not provider.free:
            continue
        rows.append(
            {
                "id": provider.id,
                "label": provider.label,
                "family": provider.family,
                "free": provider.free,
                "configured": _configured(provider.id, vault),
                "base_url": provider.base_url,
                "note": provider.note,
            }
        )
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print(f"{len(rows)} providers ({__version__} byok)")
        for row in rows:
            mark = "*" if row["configured"] else " "
            free = "free" if row["free"] else "paid"
            print(f" {mark} {row['id']:<22} {row['family']:<12} {free:<4} {row['label']}")
            if row["note"]:
                print(f"     note: {row['note']}")
    return 0


def _cmd_keys_add(args: argparse.Namespace) -> int:
    provider = get_provider(args.provider)
    secret = args.key
    if not secret:
        import getpass

        secret = getpass.getpass(f"{provider.label} API key: ")
    try:
        result = _vault().put(provider.id, secret, base_url=args.base_url, label=args.label)
    except VaultError as exc:
        print(f"error: {exc}")
        return 2
    state = "already stored" if result["duplicate"] else "stored encrypted"
    print(f"{provider.id}: key {result['id']} {state} (AES-256-GCM)")
    return 0


def _cmd_keys_list(args: argparse.Namespace) -> int:
    vault = _vault()
    try:
        rows = vault.entries()
    except VaultError as exc:
        print(f"error: {exc}")
        return 2
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("no keys stored (environment keys are still usable)")
        return 0
    for row in rows:
        base = f" base-url={row['base_url']}" if row["base_url"] else ""
        print(f"{row['provider']:<22} {row['id']} {row['label']}{base}")
    return 0


def _cmd_keys_remove(args: argparse.Namespace) -> int:
    try:
        removed = _vault().remove(args.provider, args.key_id)
    except VaultError as exc:
        print(f"error: {exc}")
        return 2
    print(f"removed {removed} key(s) for {args.provider}")
    return 0 if removed else 1


def _cmd_models(args: argparse.Namespace) -> int:
    provider = get_provider(args.provider)
    vault = _vault()
    key = _key_for(provider.id, vault)
    base_url = args.base_url or vault.base_url_for(provider.id)
    discovery: tuple[str, tuple[str, ...], str, str | None]
    if args.manual:
        discovery = (provider.id, (args.manual,), "manual", None)
    else:
        found = discover_models(provider, key, base_url)
        discovery = (found.provider, found.models, found.source, found.error)
    _pid, models, source, error = discovery
    payload = {
        "provider": provider.id,
        "source": source,
        "models": list(models),
        "error": error,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"{provider.id}: {len(models)} model(s) via {source}")
        for model in models:
            print(f"  {model}")
        if error:
            print(f"  fallback reason: {error}")
    return 0


def _cmd_ask(args: argparse.Namespace) -> int:
    vault = _vault()
    chain = args.chain or _default_chain(vault)
    if not chain:
        chain = "openai:gpt-4o-mini"
    gateway = Gateway(vault=vault, ledger=UsageLedger())
    try:
        result = gateway.generate(
            args.prompt,
            chain,
            max_tokens=args.max_tokens,
            temperature=args.temperature,
            offline_fallback=not args.no_offline,
        )
    except GatewayUnavailable as exc:
        print(f"error: {exc}")
        return 2
    if args.json:
        print(json.dumps({**result.as_dict(), "chain": chain}, indent=2))
    else:
        mode = "offline" if result.offline else f"{result.provider}:{result.model}"
        print(f"mode: {mode}")
        print(result.text)
        if result.attempts:
            failed = [
                f"{a.get('provider')}:{a.get('model')}={a.get('status')}"
                for a in result.attempts
            ]
            print(f"attempts: {', '.join(failed)}")
    return 0


def _cmd_usage(args: argparse.Namespace) -> int:
    rows = UsageLedger().tail(args.limit)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("usage ledger is empty")
        return 0
    for row in rows:
        print(
            f"{row.get('ts', '?')} {row.get('provider', '?'):<18} "
            f"{row.get('model', '?'):<24} {row.get('status', '?'):<8} "
            f"in={row.get('tokens_in', 0)} out={row.get('tokens_out', 0)} "
            f"{row.get('latency_ms', 0)}ms"
        )
    return 0


def add_commands(subparsers: Any) -> None:
    byok = subparsers.add_parser(
        "byok",
        help="BYOK multi-provider gateway: encrypted keys, discovery, fallback chains",
    )
    byok.add_argument("--version", action="version", version=f"byok {__version__}")
    bsub = byok.add_subparsers(dest="byok_command", required=True)

    providers = bsub.add_parser("providers", help="list the built-in provider catalog")
    providers.add_argument("--json", action="store_true")
    providers.add_argument("--free", action="store_true", help="only free-tier providers")
    providers.set_defaults(func=_cmd_providers)

    keys = bsub.add_parser("keys", help="manage the encrypted per-user key vault")
    ksub = keys.add_subparsers(dest="keys_command", required=True)
    add = ksub.add_parser("add", help="store a key (encrypted)")
    add.add_argument("provider")
    add.add_argument("--key", help="key value; prompted without echo when omitted")
    add.add_argument("--base-url", help="override the provider base URL")
    add.add_argument("--label", default="", help="optional human label")
    add.set_defaults(func=_cmd_keys_add)
    listing = ksub.add_parser("list", help="list stored keys (masked)")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(func=_cmd_keys_list)
    remove = ksub.add_parser("remove", help="remove one key id or all keys for a provider")
    remove.add_argument("provider")
    remove.add_argument("--key-id")
    remove.set_defaults(func=_cmd_keys_remove)

    models = bsub.add_parser("models", help="discover live models, curated fallback")
    models.add_argument("provider")
    models.add_argument("--base-url")
    models.add_argument("--manual", help="manual model id fallback")
    models.add_argument("--json", action="store_true")
    models.set_defaults(func=_cmd_models)

    ask = bsub.add_parser("ask", help="run real inference through an ordered fallback chain")
    ask.add_argument("prompt")
    ask.add_argument("--chain", help="provider:model,provider:model (comma-separated)")
    ask.add_argument("--max-tokens", type=int, default=512)
    ask.add_argument("--temperature", type=float, default=0.2)
    ask.add_argument("--json", action="store_true")
    ask.add_argument("--no-offline", action="store_true", help="exit nonzero instead of offline fallback")
    ask.set_defaults(func=_cmd_ask)

    usage = bsub.add_parser("usage", help="show the local usage ledger")
    usage.add_argument("--limit", type=int, default=20)
    usage.add_argument("--json", action="store_true")
    usage.set_defaults(func=_cmd_usage)


def run(args: argparse.Namespace) -> int:
    return int(args.func(args))
