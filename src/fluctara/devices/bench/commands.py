# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Command Handlers
"""Handlers for ``fluctara device-bench``.

The parser lives in :mod:`fluctara.cli` so the top-level command starts without
importing the device stack; this module runs only once a bench subcommand is
chosen. Every artefact is written to a new file and never overwrites one, and a
raw capture is written readable by its owner only.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from fluctara import __version__
from fluctara.contracts.conformance import canonical_conformance_json
from fluctara.contracts.device_bench import (
    BenchVerdict,
    DeviceBenchContract,
    DeviceBenchRecord,
    DeviceSessionCapture,
    DeviceUnitInventory,
    EvidenceTier,
    PayloadEncoding,
    UnitAcquisition,
    canonical_device_bench_json,
    parse_device_bench_contract,
)
from fluctara.devices.bench.evaluate import evaluate_capture
from fluctara.devices.bench.evidence import (
    load_published_evidence,
    seal_inventory_entry,
    unit_serial_digest,
)
from fluctara.devices.bench.ladder import derive_ladder
from fluctara.devices.bench.procedures import (
    ACCEPTANCE_POLICY_ID,
    ACCEPTANCE_POLICY_VERSION,
    PROCEDURES,
    BenchProcedure,
    CheckSpec,
)
from fluctara.devices.bench.replay import (
    ReplayResult,
    replay_brainflow_capture,
    replay_conformance_receipt,
    replay_lsl_capture,
)
from fluctara.devices.bench.session import (
    bench_device_info,
    record_brainflow_session,
    record_lsl_session,
)
from fluctara.devices.bench.sources import SOURCES
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceTransport, DeviceType

_CAPTURE_MODE = 0o600
_EVIDENCE_MODE = 0o644


def run_device_bench(args: argparse.Namespace) -> int:
    """Run the chosen ``device-bench`` subcommand.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed arguments; ``args.bench_command`` names the subcommand.

    Returns
    -------
    int
        ``0`` on success; ``1`` when the command fails, a replay mismatches, a
        record's verdict is not ``pass``, or a verified file is invalid.
    """
    handlers: dict[str, Callable[[argparse.Namespace], int]] = {
        "procedures": _procedures,
        "inventory": _inventory,
        "capture": _capture,
        "replay": _replay,
        "evaluate": _evaluate,
        "verify": _verify,
        "ladder": _ladder,
    }
    try:
        return handlers[args.bench_command](args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _procedures(args: argparse.Namespace) -> int:
    """Print bench procedures and acceptance criteria in text or JSON form."""
    if args.json:
        listing = {
            "acceptance_policy": {"id": ACCEPTANCE_POLICY_ID, "version": ACCEPTANCE_POLICY_VERSION},
            "procedures": [_procedure_json(bench) for bench in PROCEDURES.values()],
            "sources": [dataclasses.asdict(source) for source in SOURCES.values()],
        }
        print(json.dumps(listing, indent=2, ensure_ascii=False))
        return 0
    print(
        "Bench procedures under acceptance policy "
        f"{ACCEPTANCE_POLICY_ID} v{ACCEPTANCE_POLICY_VERSION}"
    )
    for bench in PROCEDURES.values():
        paths = ", ".join(
            f"{device.value}/{transport.value}"
            for device in sorted(bench.device_types, key=lambda item: item.value)
            for transport in sorted(bench.transports, key=lambda item: item.value)
        )
        print(f"\n{bench.procedure_id} v{bench.version}: {bench.title}")
        print(f"  tier {bench.tier.value}; paths: {paths}")
        for check in bench.checks:
            role = "required" if check.required else "informational"
            print(f"  {role:<13} {check.check_id}: {_limit_text(check)}")
    print("\nCited sources")
    for source in SOURCES.values():
        print(f"  {source.source_id}: {source.title}; {source.document}; {source.locator}")
    return 0


def _limit_text(check: CheckSpec) -> str:
    """Return a check's cited limit as an exact decimal with its unit and source."""
    if check.comparator is None or check.limit is None:
        return "no cited limit"
    value = Decimal(check.limit).scaleb(check.scale_exponent).normalize()
    unit = "" if check.unit_ucum == "1" else f" {check.unit_ucum}"
    return f"{check.comparator.value} {value:f}{unit} [{check.source_id}]"


def _procedure_json(bench: BenchProcedure) -> dict[str, Any]:
    """Render a procedure with its version, sources and optional test frequency."""
    return {
        "procedure_id": bench.procedure_id,
        "version": bench.version,
        "title": bench.title,
        "tier": bench.tier.value,
        "device_types": sorted(device.value for device in bench.device_types),
        "transports": sorted(transport.value for transport in bench.transports),
        "steps": list(bench.steps),
        "rationale": list(bench.rationale),
        "checks": [
            {
                **dataclasses.asdict(check),
                "comparator": None if check.comparator is None else check.comparator.value,
            }
            for check in bench.checks
        ],
        "counter": None if bench.counter is None else dataclasses.asdict(bench.counter),
        "test_signal_hz": None if bench.test_signal_hz is None else str(bench.test_signal_hz),
    }


def _inventory(args: argparse.Namespace) -> int:
    """Seal a device inventory entry and write it to a new path."""
    output = _new_path(args.output)
    entry = seal_inventory_entry(
        entry_id=args.entry_id,
        device_type=_device(args.device),
        unit_serial_sha256=unit_serial_digest(args.unit_serial),
        received_on=args.received_on,
        acquisition=UnitAcquisition(args.acquisition),
        supplier=args.supplier,
    )
    _write(output, entry, _EVIDENCE_MODE)
    print(f"Inventory entry {entry.entry_id}: {entry.entry_sha256}")
    print(f"Written: {output}")
    return 0


def _capture(args: argparse.Namespace) -> int:
    """Record a session for the selected device and save the capture to a new file."""
    output = _new_path(args.output)
    device_type = _device(args.device)
    info = DEVICE_CATALOG[device_type]
    if any(path.transport is DeviceTransport.LSL_LOCAL for path in info.paths) and not any(
        path.transport is DeviceTransport.BRAINFLOW_LOCAL for path in info.paths
    ):
        capture = record_lsl_session(
            device_type,
            synthetic=args.synthetic_board,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id=args.capture_id,
            duration_s=args.duration_s,
            unit_serial_sha256=unit_serial_digest(args.unit_serial),
            firmware_version=args.firmware_version,
            site_id=args.site_id,
            stream_type=getattr(args, "lsl_stream_type", "EEG"),
            stream_name=getattr(args, "lsl_stream_name", None),
            hardware_revision=args.hardware_revision,
        )
    else:
        capture = record_brainflow_session(
            device_type,
            synthetic=args.synthetic_board,
            tier=EvidenceTier.SIGNAL_PATH,
            capture_id=args.capture_id,
            duration_s=args.duration_s,
            unit_serial_sha256=unit_serial_digest(args.unit_serial),
            firmware_version=args.firmware_version,
            site_id=args.site_id,
            hardware_revision=args.hardware_revision,
            serial_port=args.serial_port,
            mac_address=args.mac_address,
        )
    _write(output, capture, _CAPTURE_MODE)
    print(
        f"Capture {capture.capture_id} ({capture.authority.value}): {len(capture.packets)} "
        f"blocks under {capture.procedure_id} v{capture.procedure_version}"
    )
    print(f"Capture digest: {capture.capture_sha256}")
    print(f"Written: {output}")
    return 0


def _replay_capture(capture: DeviceSessionCapture) -> ReplayResult | None:
    """Replay a capture through its transport adapter, or ``None`` for browser bytes."""
    info = bench_device_info(capture)
    if capture.payload_encoding is PayloadEncoding.BRAINFLOW_ROWS_F64LE:
        return replay_brainflow_capture(capture, info)
    if capture.payload_encoding is PayloadEncoding.LSL_CHUNK_F64LE:
        return replay_lsl_capture(capture, info)
    return None


def _replay(args: argparse.Namespace) -> int:
    """Replay a capture and require both a matching result and a passing receipt."""
    output = None if args.output is None else _new_path(args.output)
    capture = _load_capture(args.capture)
    result = _replay_capture(capture)
    if result is None:
        raise ValueError(
            f"{capture.payload_encoding.value} captures do not replay in Python; "
            "transport_bytes captures replay in the browser harness"
        )
    receipt = replay_conformance_receipt(capture, result)
    rendered = canonical_conformance_json(receipt)
    if output is not None:
        _write_text(output, rendered + "\n", _EVIDENCE_MODE)
    if args.json:
        print(rendered)
    else:
        total = len(capture.packets)
        if result.matches:
            print(f"Replay matched {total} of {total} frames: capture={capture.capture_id}")
        else:
            mismatched = ", ".join(str(index) for index in result.mismatched_indices)
            print(f"Replay mismatched frames {mismatched}: capture={capture.capture_id}")
        verdict = "passed" if receipt.passed else "failed"
        print(f"Conformance receipt {verdict}: {receipt.receipt_sha256}")
        if output is not None:
            print(f"Written: {output}")
    return 0 if result.matches and receipt.passed else 1


def _evaluate(args: argparse.Namespace) -> int:
    """Evaluate the capture and return success only for a passing bench verdict."""
    output = None if args.output is None else _new_path(args.output)
    capture = _load_capture(args.capture)
    info = bench_device_info(capture)
    replay = _replay_capture(capture)
    receipt = None if replay is None else replay_conformance_receipt(capture, replay)
    record = evaluate_capture(
        capture,
        info=info,
        replay=replay,
        receipt=receipt,
        record_id=args.record_id,
        operator_id=args.operator_id,
        evaluator_version=__version__,
        evaluated_at_utc_us=time.time_ns() // 1_000,
        limitations=tuple(args.limitation),
    )
    if output is not None:
        _write(output, record, _EVIDENCE_MODE)
    if args.json:
        print(canonical_device_bench_json(record))
    else:
        if replay is None:
            print(
                f"Note: replay is unavailable for {capture.payload_encoding.value}; "
                "checks that need decoded frames stay not measured."
            )
        print(
            f"Bench record {record.record_id}: verdict {record.verdict.value} "
            f"({record.record_sha256})"
        )
        for check in record.checks:
            role = "required" if check.required else "informational"
            print(f"  {check.outcome.value:<14} {role:<13} {check.check_id}")
        if output is not None:
            print(f"Written: {output}")
    return 0 if record.verdict is BenchVerdict.PASS else 1


def _verify(args: argparse.Namespace) -> int:
    """Parse the supplied bench files and report failure if any verification fails."""
    failures = 0
    for name in args.paths:
        try:
            contract = parse_device_bench_contract(Path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            failures += 1
            print(f"invalid {name}: {exc}", file=sys.stderr)
            continue
        identifier, digest = _identity(contract)
        signed = " signed" if isinstance(contract, DeviceBenchRecord) and contract.signature else ""
        print(f"ok {name}: {contract.schema_id} {identifier} {digest}{signed}")
    return 1 if failures else 0


def _ladder(args: argparse.Namespace) -> int:
    """Derive and display device qualification levels from published evidence."""
    inventory, records = load_published_evidence(Path(args.evidence))
    ladder = derive_ladder(inventory=inventory, records=records)
    if args.json:
        rows = [
            {
                "device_type": standing.device_type.value,
                "transport": standing.transport.value,
                "rung": standing.rung.value,
                "evidence": list(standing.evidence),
            }
            for standing in ladder.values()
        ]
        print(json.dumps(rows, indent=2))
        return 0
    for standing in ladder.values():
        print(
            f"{standing.device_type.value:<28} {standing.transport.value:<22} "
            f"{standing.rung.value:<22} {len(standing.evidence)} evidence"
        )
    return 0


def _identity(contract: DeviceBenchContract) -> tuple[str, str]:
    """Return the identifying key and digest for a supported bench contract."""
    if isinstance(contract, DeviceSessionCapture):
        return contract.capture_id, contract.capture_sha256
    if isinstance(contract, DeviceUnitInventory):
        return contract.entry_id, contract.entry_sha256
    return contract.record_id, contract.record_sha256


def _device(value: str) -> DeviceType:
    """Parse a device identifier and reject values outside the catalogue."""
    try:
        return DeviceType(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a catalogue device") from None


def _load_capture(name: str) -> DeviceSessionCapture:
    """Read a bench file and require a device session capture."""
    contract = parse_device_bench_contract(Path(name).read_text(encoding="utf-8"))
    if not isinstance(contract, DeviceSessionCapture):
        raise ValueError(f"{name} is not a device session capture")
    return contract


def _new_path(name: str) -> Path:
    """Reject an output path that already exists."""
    path = Path(name)
    if path.exists():
        raise ValueError(f"refusing to overwrite {path}")
    return path


def _write(path: Path, contract: DeviceBenchContract, mode: int) -> None:
    """Render the canonical bench contract as indented JSON with a final newline."""
    rendered = json.dumps(
        json.loads(canonical_device_bench_json(contract)), indent=2, ensure_ascii=False
    )
    _write_text(path, rendered + "\n", mode)


def _write_text(path: Path, text: str, mode: int) -> None:
    """Create parent directories and write the text exclusively with the requested mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(text)
    path.chmod(mode)
