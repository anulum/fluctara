# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench CLI Integration Tests
"""``fluctara device-bench`` end to end: inventory, capture, replay, evaluate, verify, ladder.

The capture runs on BrainFlow's synthetic board through the production adapter,
so every artefact is real and every verdict is derived. The synthetic board does
not emit the ADS1299 test square wave, so its Cyton record fails the test-signal
frequency check, and as a synthetic record it cannot be published either way.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import struct
from collections.abc import Iterator
from pathlib import Path

import pytest
from brainflow.board_shim import BoardShim

from fluctara.cli import main
from fluctara.contracts.conformance import AdapterConformanceReceipt
from fluctara.contracts.device_bench import (
    ZERO_DIGEST,
    BenchVerdict,
    CaptureAuthority,
    CheckOutcome,
    DeviceBenchRecord,
    DeviceSessionCapture,
    DeviceUnitInventory,
)
from fluctara.devices.bench.evidence import unit_serial_digest
from fluctara.devices.bench.procedures import PROCEDURES
from fluctara.devices.bench.sources import SOURCES

FIXTURES = Path("tests/fixtures")
SERIAL = "CYTON-BENCH-0001"


@pytest.fixture(autouse=True)
def _quiet_brainflow_sessions() -> Iterator[None]:
    BoardShim.disable_board_logger()
    yield
    BoardShim.release_all_sessions()


def _bench(*arguments: str) -> int:
    return main(["device-bench", *arguments])


def _capture(path: Path) -> int:
    return _bench(
        "capture",
        "--device",
        "openbci_cyton",
        "--synthetic-board",
        "--capture-id",
        "cli.synthetic.0001",
        "--duration-s",
        "0.5",
        "--unit-serial",
        SERIAL,
        "--firmware-version",
        "v3.1.2",
        "--site-id",
        "bench.cli-test",
        "--output",
        str(path),
    )


def _tampered(capture: DeviceSessionCapture, path: Path) -> Path:
    """Write ``capture`` with one EEG sample of block 1 raised by 1 uV, resealed."""
    payload = capture.model_dump(mode="json", by_alias=True)
    raw = bytearray(capture.packets[1].payload())
    samples_in_block = len(raw) // 8 // BoardShim.get_num_rows(-1)
    offset = BoardShim.get_eeg_channels(-1)[0] * samples_in_block * 8
    (value,) = struct.unpack_from("<d", raw, offset)
    struct.pack_into("<d", raw, offset, value + 1.0)
    payload["packets"][1]["payload_b64"] = base64.b64encode(bytes(raw)).decode()
    payload["capture_sha256"] = ZERO_DIGEST
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["capture_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_device_bench_without_a_subcommand_prints_its_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Device bench without a subcommand prints its help."""
    assert _bench() == 0
    out = capsys.readouterr().out
    for command in ("procedures", "inventory", "capture", "replay", "evaluate", "verify"):
        assert command in out


def test_procedures_list_every_procedure_and_cited_source(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Procedures list every procedure and cited source."""
    assert _bench("procedures") == 0
    out = capsys.readouterr().out
    assert "acceptance policy fluctara.bench.acceptance v1" in out
    assert "declared_rate_hz: eq 250 Hz [openbci.cyton.sample_rate]" in out
    assert "rate_error_abs_ppb: le 0.025 [ti.ads1299.oscillator]" in out
    assert "flatline_channels: eq 0 [openbci.cyton.test_signal]" in out
    assert "signal_path_reference: no cited limit" in out
    for procedure_id, version in PROCEDURES:
        assert f"{procedure_id} v{version}" in out
    for source_id in SOURCES:
        assert source_id in out

    assert _bench("procedures", "--json") == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing["acceptance_policy"] == {"id": "fluctara.bench.acceptance", "version": 1}
    assert [(p["procedure_id"], p["version"]) for p in listing["procedures"]] == list(PROCEDURES)
    cloud = next(p for p in listing["procedures"] if p["procedure_id"] == "bench.cloud.import")
    assert cloud["transports"] == ["cloud_oauth"]
    assert cloud["device_types"] == [
        "fitbit",
        "oura_ring",
        "polar_h10",
        "polar_verity",
        "whoop_band",
        "withings",
    ]
    assert "no live signal" in cloud["title"]
    assert "--replay" in " ".join(cloud["steps"])
    (reference,) = cloud["checks"]
    assert reference["required"] and reference["limit"] is None
    assert reference["check_id"] == "signal_path_reference"
    cyton = listing["procedures"][0]
    assert cyton["test_signal_hz"] == "125/128"
    assert cyton["counter"] == {"modulus": 256, "divisor": 1}
    assert {source["source_id"] for source in listing["sources"]} == set(SOURCES)


def test_the_bench_workflow_runs_end_to_end_on_the_synthetic_board(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The bench workflow runs end to end on the synthetic board."""
    inventory = tmp_path / "evidence" / "inventory-cyton-0001.json"
    assert (
        _bench(
            "inventory",
            "--entry-id",
            "bench.inventory.cyton.0001",
            "--device",
            "openbci_cyton",
            "--unit-serial",
            SERIAL,
            "--received-on",
            "2026-12-04",
            "--acquisition",
            "loan",
            "--supplier",
            "Bench test supplier.",
            "--output",
            str(inventory),
        )
        == 0
    )
    entry = DeviceUnitInventory.model_validate_json(inventory.read_text(encoding="utf-8"))
    assert entry.unit_serial_sha256 == unit_serial_digest(SERIAL)
    assert SERIAL not in inventory.read_text(encoding="utf-8")
    assert entry.entry_sha256 in capsys.readouterr().out

    capture_path = tmp_path / "capture.json"
    assert _capture(capture_path) == 0
    capture = DeviceSessionCapture.model_validate_json(capture_path.read_text(encoding="utf-8"))
    assert capture.authority is CaptureAuthority.SYNTHETIC_FIXTURE
    assert capture.target.unit_serial_sha256 == entry.unit_serial_sha256
    assert capture_path.stat().st_mode & 0o777 == 0o600
    assert capture.capture_sha256 in capsys.readouterr().out

    receipt_path = tmp_path / "receipt.json"
    assert _bench("replay", "--capture", str(capture_path), "--output", str(receipt_path)) == 0
    out = capsys.readouterr().out
    assert f"Replay matched {len(capture.packets)} of {len(capture.packets)} frames" in out
    receipt = AdapterConformanceReceipt.model_validate_json(receipt_path.read_text("utf-8"))
    assert receipt.passed
    assert _bench("replay", "--capture", str(capture_path), "--json") == 0
    assert json.loads(capsys.readouterr().out)["receipt_sha256"] == receipt.receipt_sha256

    tampered = _tampered(capture, tmp_path / "tampered.json")
    assert _bench("replay", "--capture", str(tampered)) == 1
    assert "Replay mismatched frames 1:" in capsys.readouterr().out
    assert (
        _bench(
            "evaluate",
            "--capture",
            str(tampered),
            "--record-id",
            "bench.record.tampered.0001",
            "--operator-id",
            "bench.operator",
            "--limitation",
            "Tampered rehearsal capture.",
        )
        == 1
    )
    out = capsys.readouterr().out
    assert "verdict fail" in out
    assert "Written:" not in out

    record_path = tmp_path / "record.json"
    status = _bench(
        "evaluate",
        "--capture",
        str(capture_path),
        "--record-id",
        "bench.record.cli.0001",
        "--operator-id",
        "bench.operator",
        "--limitation",
        "Synthetic board rehearsal; not a unit.",
        "--output",
        str(record_path),
    )
    record = DeviceBenchRecord.model_validate_json(record_path.read_text(encoding="utf-8"))
    required = {check.check_id: check.outcome for check in record.checks if check.required}
    assert status == 1
    assert required == {
        "declared_rate_hz": CheckOutcome.PASS,
        "rate_error_abs_ppb": CheckOutcome.PASS,
        "test_signal_frequency_error_abs_ppb": CheckOutcome.FAIL,
        "flatline_channels": CheckOutcome.PASS,
    }
    assert record.verdict is BenchVerdict.FAIL
    assert record.replay_passed is True
    assert record.replay_receipt_sha256 == receipt.receipt_sha256
    assert "verdict fail" in capsys.readouterr().out
    assert (
        _bench(
            "evaluate",
            "--capture",
            str(capture_path),
            "--record-id",
            "bench.record.cli.0002",
            "--operator-id",
            "bench.operator",
            "--limitation",
            "Rehearsal.",
            "--json",
        )
        == 1
    )
    assert json.loads(capsys.readouterr().out)["verdict"] == "fail"

    assert _bench("verify", str(inventory), str(capture_path), str(record_path)) == 0
    out = capsys.readouterr().out
    for digest in (entry.entry_sha256, capture.capture_sha256, record.record_sha256):
        assert digest in out

    assert _bench("ladder", "--evidence", str(inventory.parent)) == 0
    assert "openbci_cyton" in capsys.readouterr().out
    assert _bench("ladder", "--evidence", str(inventory.parent), "--json") == 0
    ladder = {
        (row["device_type"], row["transport"]): row for row in json.loads(capsys.readouterr().out)
    }
    assert ladder["openbci_cyton", "brainflow_local"]["rung"] == "unit_received"
    assert ladder["openbci_cyton", "brainflow_local"]["evidence"] == [entry.entry_sha256]

    shutil.copy(record_path, inventory.parent / "record.json")
    assert _bench("ladder", "--evidence", str(inventory.parent)) == 1
    assert "synthetic records cannot be published" in capsys.readouterr().err


def test_a_transport_bytes_capture_is_evaluated_without_replay_and_stays_incomplete(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A browser transport_bytes capture evaluates without Python replay and stays incomplete."""
    payload = json.loads((FIXTURES / "device_session_capture_v1.json").read_text("utf-8"))
    payload["target"].update(device_type="polar_h10", transport="web_bluetooth")
    payload.update(
        payload_encoding="transport_bytes",
        procedure_id="bench.signal_path.unreferenced",
        capture_sha256=ZERO_DIGEST,
    )
    for packet in payload["packets"]:
        packet["channel"] = "ble:0x2a37"
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload["capture_sha256"] = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
    capture_path = tmp_path / "ble-capture.json"
    capture_path.write_text(json.dumps(payload), encoding="utf-8")
    record_path = tmp_path / "record.json"
    assert _bench("replay", "--capture", str(capture_path)) == 1
    assert "do not replay in Python" in capsys.readouterr().err
    assert (
        _bench(
            "evaluate",
            "--capture",
            str(capture_path),
            "--record-id",
            "bench.record.ble.0001",
            "--operator-id",
            "bench.operator",
            "--limitation",
            "Hand-built browser transport_bytes capture.",
            "--output",
            str(record_path),
        )
        == 1
    )
    record = DeviceBenchRecord.model_validate_json(record_path.read_text(encoding="utf-8"))
    assert record.verdict is BenchVerdict.INCOMPLETE
    assert record.replay_passed is None
    checks = {check.check_id: check.outcome for check in record.checks}
    assert checks["signal_path_reference"] is CheckOutcome.NOT_MEASURED
    assert "replay is unavailable for transport_bytes" in capsys.readouterr().out


def test_the_committed_evidence_directory_loads(capsys: pytest.CaptureFixture[str]) -> None:
    """The committed evidence directory loads."""
    assert _bench("ladder") == 0
    out = capsys.readouterr().out
    assert out.count("adapter_implemented") == 48


def test_failures_are_reported_without_writing_or_overwriting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Failures are reported without writing or overwriting."""
    existing = tmp_path / "existing.json"
    existing.write_text("{}", encoding="utf-8")
    assert _capture(existing) == 1
    assert "refusing to overwrite" in capsys.readouterr().err
    assert existing.read_text(encoding="utf-8") == "{}"

    bad_device = [
        "inventory",
        "--entry-id",
        "x.1",
        "--device",
        "not_a_device",
        "--unit-serial",
        "S",
        "--received-on",
        "2026-12-04",
        "--acquisition",
        "loan",
        "--supplier",
        "S.",
        "--output",
        str(tmp_path / "bad.json"),
    ]
    assert _bench(*bad_device) == 1
    assert "not a catalogue device" in capsys.readouterr().err
    assert not (tmp_path / "bad.json").exists()

    tampered = json.loads((FIXTURES / "device_bench_record_v1.json").read_text("utf-8"))
    tampered["operator_id"] = "someone.else"
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    assert _bench("verify", str(FIXTURES / "device_bench_record_v1.json"), str(tampered_path)) == 1
    captured = capsys.readouterr()
    assert "record digest is invalid" in captured.err
    assert "fixture.record.cyton.0001" in captured.out

    assert _bench("replay", "--capture", str(FIXTURES / "device_bench_record_v1.json")) == 1
    assert "not a device session capture" in capsys.readouterr().err
    assert _bench("ladder", "--evidence", str(tmp_path / "absent")) == 1
    assert "not a directory" in capsys.readouterr().err
