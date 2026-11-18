# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Edge Runtime CLI Integration Tests
"""Exercise the public local process surface against real encrypted SQLite state."""

from __future__ import annotations

import json
import runpy
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.edge_runtime.cli import main
from fluctara.edge_runtime.contracts import AttestationLevel
from fluctara.edge_runtime.sync_contracts import EdgeSyncBatch
from tests.unit.edge_runtime_test_support import (
    NOW,
    TRUSTED_KEYS,
    acknowledgement,
    attestation,
    compilation_request,
    package_update,
)


def _write(path: Path, value: Any) -> Path:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json", by_alias=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _base(tmp_path: Path) -> tuple[list[str], Path]:
    key = tmp_path / "edge.key"
    key.write_bytes(b"c" * 32)
    trusted = _write(tmp_path / "trusted.json", TRUSTED_KEYS)
    database = tmp_path / "edge.db"
    return [
        "--database",
        str(database),
        "--key-file",
        str(key),
        "--runtime-id",
        "runtime-1",
        "--trusted-keys",
        str(trusted),
    ], database


def _output(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(capsys.readouterr().out))


def test_cli_install_compile_stop_sync_acknowledge_delete_and_status(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base, _database = _base(tmp_path)
    assert main([*base, "status"]) == 0
    assert _output(capsys)["state"] == "idle"

    update = _write(tmp_path / "update.json", package_update())
    assert main([*base, "install", "--update", str(update), "--now", NOW.isoformat()]) == 0
    assert _output(capsys) == {"installed": True}

    request = _write(tmp_path / "request.json", compilation_request())
    assert main([*base, "compile", "--request", str(request)]) == 0
    assert _output(capsys)["package_sha256"] == package_update().package.package_sha256
    assert main([*base, "stop", "--reason", "operator_requested"]) == 0
    assert _output(capsys)["state"] == "stopped"

    policy = _write(
        tmp_path / "policy.json",
        {
            "policy_id": "policy-cli",
            "purpose_id": "support-receipts",
            "event_kinds": ["output_stopped", "package_installed", "protocol_compiled"],
            "fields": ["event_kind", "package_sha256", "result_sha256", "stop_reason"],
            "max_items": 32,
            "expires_at": (NOW + timedelta(days=1)).isoformat(),
        },
    )
    assert main([*base, "sync-batch", "--policy", str(policy), "--now", NOW.isoformat()]) == 0
    batch_body = _output(capsys)
    batch = EdgeSyncBatch.model_validate(batch_body)
    batch_path = _write(tmp_path / "batch.json", batch)
    ack_path = _write(tmp_path / "ack.json", acknowledgement(batch))
    assert (
        main(
            [
                *base,
                "acknowledge",
                "--batch",
                str(batch_path),
                "--acknowledgement",
                str(ack_path),
            ]
        )
        == 0
    )
    assert _output(capsys)["acknowledged_events"] == len(batch.items)

    delete_args = [*base, "delete"]
    for item in batch.items:
        delete_args.extend(("--event-id", item.header.event_id))
    assert main(delete_args) == 0
    assert len(_output(capsys)["deletion_receipt"]) == 64

    assert main([*base, "status"]) == 0
    status = _output(capsys)
    assert status["deleted_payloads"] == len(batch.items)
    assert status["pending_events"] == 1


def test_cli_attestation_hex_key_and_rejection_paths(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base, _database = _base(tmp_path)
    Path(base[3]).write_text((b"c" * 32).hex(), encoding="ascii")
    required = _write(
        tmp_path / "required.json",
        package_update(required=AttestationLevel.HOST_VERIFIED),
    )
    proof = _write(tmp_path / "attestation.json", attestation())
    assert (
        main(
            [
                *base,
                "install",
                "--update",
                str(required),
                "--attestation",
                str(proof),
                "--now",
                NOW.isoformat(),
            ]
        )
        == 0
    )
    assert _output(capsys) == {"installed": True}

    invalid = _write(tmp_path / "invalid.json", ["not", "trusted keys"])
    invalid_base = [*base]
    invalid_base[-1] = str(invalid)
    assert main([*invalid_base, "status"]) == 2
    assert "trusted package keys" in capsys.readouterr().err

    invalid.write_text("{", encoding="utf-8")
    assert main([*invalid_base, "status"]) == 2
    assert "invalid JSON input" in capsys.readouterr().err

    Path(base[3]).write_text("z" * 64, encoding="ascii")
    assert main([*base, "status"]) == 2
    assert "neither raw nor hexadecimal" in capsys.readouterr().err

    missing_base = [*base]
    missing_base[3] = str(tmp_path / "missing.key")
    assert main([*missing_base, "status"]) == 2
    assert "No such file" in capsys.readouterr().err


def test_cli_refuses_an_unrepresentable_compile_time_without_a_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A compile_at with no UTC form is a reported rejection, not an OverflowError."""

    base, _database = _base(tmp_path)
    update = _write(tmp_path / "update.json", package_update())
    assert main([*base, "install", "--update", str(update), "--now", NOW.isoformat()]) == 0
    capsys.readouterr()
    assert main([*base, "status"]) == 0
    before = _output(capsys)
    body = compilation_request().model_dump(mode="json", by_alias=True)
    body["compile_at"] = "9999-12-31T23:59:59-14:00"
    request = _write(tmp_path / "request.json", body)
    assert main([*base, "compile", "--request", str(request)]) == 2
    error = capsys.readouterr().err
    assert "edge runtime rejected operation" in error
    assert "timestamp is outside the representable UTC range" in error
    assert main([*base, "status"]) == 0
    assert _output(capsys) == before


def test_module_entry_point_executes_public_status_command(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base, _database = _base(tmp_path)
    monkeypatch.setattr(sys, "argv", ["fluctara.edge_runtime", *base, "status"])
    with pytest.raises(SystemExit, match="0"):
        runpy.run_module("fluctara.edge_runtime.__main__", run_name="__main__")
    assert _output(capsys)["state"] == "idle"
