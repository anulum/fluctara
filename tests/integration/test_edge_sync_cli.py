# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Smartwatch Edge Sync CLI Tests
"""Public CLI replay, receipt output and failure-path tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fluctara.cli import main
from fluctara.contracts.edge_sync import EdgeSyncReceipt

FIXTURE = Path("tests/fixtures/edge_sync_suite_v1.json")


def test_cli_runs_real_fixture_and_writes_receipt(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "receipt.json"
    assert main(["edge-sync", "--fixture", str(FIXTURE), "--output", str(output)]) == 0
    receipt = EdgeSyncReceipt.model_validate_json(output.read_text(encoding="utf-8"))
    assert receipt.passed is True
    assert receipt.authority == "replay"
    captured = capsys.readouterr()
    assert "Edge-sync replay passed" in captured.out
    assert "documented_architecture_and_replay_only" in captured.out


def test_cli_json_is_deterministic(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["edge-sync", "--fixture", str(FIXTURE), "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert main(["edge-sync", "--fixture", str(FIXTURE), "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert first == second


def test_cli_rejects_missing_or_receipt_fixture(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing.json"
    assert main(["edge-sync", "--fixture", str(missing)]) == 1
    assert "Error:" in capsys.readouterr().err

    receipt = tmp_path / "receipt.json"
    assert main(["edge-sync", "--fixture", str(FIXTURE), "--output", str(receipt)]) == 0
    capsys.readouterr()
    assert main(["edge-sync", "--fixture", str(receipt)]) == 1
    assert "fixture must contain an edge-sync suite" in capsys.readouterr().err
