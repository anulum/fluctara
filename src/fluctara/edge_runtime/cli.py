# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Edge Runtime CLI
"""Local process interface for encrypted edge custody and explicit synchronisation."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from fluctara.contracts.protocol_package import ProtocolCompilationRequest
from fluctara.edge_runtime.codec import EdgeCodecError
from fluctara.edge_runtime.contracts import EdgeAttestation, EdgePackageUpdate
from fluctara.edge_runtime.runtime import EdgeRuntime, EdgeRuntimeError
from fluctara.edge_runtime.store import EdgeRuntimeStore, EdgeStoreError
from fluctara.edge_runtime.sync_contracts import (
    EdgeDisclosurePolicy,
    EdgeSyncAcknowledgement,
    EdgeSyncBatch,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the local edge-runtime command parser."""

    parser = argparse.ArgumentParser(prog="python -m fluctara.edge_runtime")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument("--runtime-id", required=True)
    parser.add_argument("--trusted-keys", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    install = commands.add_parser("install")
    install.add_argument("--update", required=True, type=Path)
    install.add_argument("--attestation", type=Path)
    install.add_argument("--now", type=datetime.fromisoformat)
    compile_command = commands.add_parser("compile")
    compile_command.add_argument("--request", required=True, type=Path)
    stop = commands.add_parser("stop")
    stop.add_argument("--reason", required=True)
    batch = commands.add_parser("sync-batch")
    batch.add_argument("--policy", required=True, type=Path)
    batch.add_argument("--now", type=datetime.fromisoformat)
    acknowledge = commands.add_parser("acknowledge")
    acknowledge.add_argument("--batch", required=True, type=Path)
    acknowledge.add_argument("--acknowledgement", required=True, type=Path)
    delete = commands.add_parser("delete")
    delete.add_argument("--event-id", required=True, action="append")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute one fail-closed local edge-runtime operation."""

    args = build_parser().parse_args(argv)
    try:
        key = _load_key(args.key_file)
        trusted = _load_trusted_keys(args.trusted_keys)
        with EdgeRuntimeStore(args.database, key, args.runtime_id) as store:
            runtime = EdgeRuntime(store, trusted)
            result = _dispatch(runtime, args)
        _write_json(result)
        return 0
    except (EdgeCodecError, EdgeRuntimeError, EdgeStoreError, OSError, ValidationError) as exc:
        print(f"edge runtime rejected operation: {exc}", file=sys.stderr)
        return 2


def _dispatch(runtime: EdgeRuntime, args: argparse.Namespace) -> Any:
    if args.command == "status":
        return runtime.status()
    if args.command == "install":
        update = EdgePackageUpdate.model_validate(_read_json(args.update))
        attestation = (
            EdgeAttestation.model_validate(_read_json(args.attestation))
            if args.attestation is not None
            else None
        )
        return {"installed": runtime.install_update(update, attestation=attestation, now=args.now)}
    if args.command == "compile":
        request = ProtocolCompilationRequest.model_validate(_read_json(args.request))
        return runtime.compile(request)
    if args.command == "stop":
        return runtime.stop(args.reason)
    if args.command == "sync-batch":
        policy = EdgeDisclosurePolicy.model_validate(_read_json(args.policy))
        return runtime.build_sync_batch(policy, now=args.now)
    if args.command == "acknowledge":
        batch = EdgeSyncBatch.model_validate(_read_json(args.batch))
        acknowledgement = EdgeSyncAcknowledgement.model_validate(_read_json(args.acknowledgement))
        return runtime.acknowledge_sync(batch, acknowledgement)
    return {"deletion_receipt": runtime.delete_acknowledged_payloads(tuple(args.event_id))}


def _load_key(path: Path) -> bytes:
    data = path.read_bytes().strip()
    if len(data) == 64:
        try:
            return bytes.fromhex(data.decode("ascii"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise EdgeCodecError("edge key file is neither raw nor hexadecimal") from exc
    return data


def _load_trusted_keys(path: Path) -> dict[str, str]:
    value = _read_json(path)
    if (
        not isinstance(value, dict)
        or not value
        or not all(
            isinstance(key, str) and isinstance(public_key, str)
            for key, public_key in value.items()
        )
    ):
        raise EdgeRuntimeError("trusted package keys must be a non-empty JSON object")
    return value


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EdgeRuntimeError(f"invalid JSON input: {path.name}") from exc


def _write_json(value: Any) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json", by_alias=True)
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


__all__ = ["build_parser", "main"]
