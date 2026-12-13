# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HTTP parity semantics
"""Exercise public comparisons and standalone process failures."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.parity import (
    EndpointCase,
    ResponseSnapshot,
    compare_snapshots,
    probe_standalone_import,
    run_endpoint_case,
    run_standalone_endpoint_cases,
)


@pytest.mark.parametrize(
    ("left", "right", "tolerance", "matches"),
    [
        (True, 1, 0, False),
        (0, False, 10, False),
        (True, False, 1, False),
        (None, None, 0, True),
        (True, True, 0, True),
        (2**53 + 1, 2**53, 0, False),
        (2**53 + 1, float(2**53), 0.5, False),
        (2**53 + 1, float(2**53), 1, True),
        (10**350, 10**350 + 1, 0, False),
        (1.25, 1, 0.25, True),
        (1.25, 1, 0.24, False),
        ({"samples": [1, True]}, {"samples": [1, 1]}, 0, False),
        ({"samples": [1.25, 2]}, {"samples": [1, 2]}, 0.25, True),
        ([1], [1, 2], 0, False),
        ({"a": None}, {"b": None}, 0, False),
        ("1", 1, 0, False),
        ("alpha", "alpha", 0, True),
        ([1], {"0": 1}, 0, False),
        (float("inf"), float("inf"), 0, False),
        (1, float("nan"), 0, False),
    ],
)
def test_semantic_equality(left: object, right: object, tolerance: float, matches: bool) -> None:
    """Compare selected JSON values without losing type, structure or numeric precision."""
    case = EndpointCase(
        "state",
        "get",
        "/api/v3/scpn/state",
        semantic_paths=("state.value",),
        numeric_tolerance=tolerance,
    )
    report = compare_snapshots(
        case,
        standalone=ResponseSnapshot(200, {"state": {"value": left}}, 1),
        fluctara=ResponseSnapshot(200, {"state": {"value": right}}, 2),
    )
    assert report.passed is matches
    assert report.to_dict()["field_results"]["state.value"]["matches"] is matches


@pytest.mark.parametrize("tolerance", [-1, True, float("inf"), float("nan")])
def test_invalid_tolerance(tolerance: float) -> None:
    """Refuse an invalid tolerance at case construction."""
    with pytest.raises(ValueError, match="tolerance"):
        EndpointCase("state", "GET", "/health", numeric_tolerance=tolerance)


def test_duplicate_cases_are_rejected_before_import(tmp_path: Path) -> None:
    """Two cases cannot silently overwrite one another in a batch."""
    cases = (EndpointCase("state", "GET", "/health"), EndpointCase("state", "GET", "/live"))
    with pytest.raises(ValueError, match="Duplicate"):
        run_standalone_endpoint_cases(tmp_path, cases)


def test_missing_installation(tmp_path: Path) -> None:
    """Distinguish missing Python from an absent application package."""
    unavailable = probe_standalone_import(
        tmp_path, python_executable=str(tmp_path / "missing-python")
    )
    assert not unavailable.importable and unavailable.error_type == "FileNotFoundError"
    missing = probe_standalone_import(tmp_path)
    diagnostic = json.loads(json.dumps(missing.to_dict()))
    assert not diagnostic["importable"] and diagnostic["missing_module"] == "ccw_application"
    with pytest.raises(RuntimeError, match="Standalone endpoint execution failed"):
        run_standalone_endpoint_cases(tmp_path, (EndpointCase("status", "GET", "/health"),))


def test_local_responses(client: TestClient) -> None:
    """Preserve text and JSON bodies and distinguish missing fields from nulls."""
    page = run_endpoint_case(client, EndpointCase("dashboard", "GET", "/static/index.html"))
    assert page.status_code == 200 and "<html" in page.json_body.lower()
    health = EndpointCase(
        "status",
        "get",
        "/health",
        semantic_paths=(
            "api",
            "components",
        ),
    )
    live = run_endpoint_case(client, health)
    assert live.status_code == 200 and live.json_body["api"] == "ok"
    comparison = compare_snapshots(health, standalone=page, fluctara=live)
    assert not comparison.passed and comparison.field_results["api"].standalone_missing
    assert comparison.field_results["components"].fluctara_missing
    assert json.loads(json.dumps(live.to_dict()))["elapsed_ms"] >= 0
    with pytest.raises(ValueError, match="Unsupported HTTP method"):
        run_endpoint_case(client, EndpointCase("trace", "OPTIONS", "/health"))
