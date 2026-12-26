# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HTTP response diagnostics policy
"""Run the API refusal gate against production routes and deliberately regressed copies."""

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures("pro_members")

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "tools/check_response_refusals.py"
API = ROOT / "src/fluctara/api/v1"


def test_reviewed_api_passes() -> None:
    """Scan the complete route tree with the same command as the CI job."""
    subprocess.run([sys.executable, str(GATE)], check=True, cwd=ROOT)


@pytest.mark.parametrize(
    ("catch", "message"),
    [
        ("ValueError", "str(exc)"),
        ("(UnknownScoreTypeError, ValueError)", "str(exc)"),
        ("Exception", 'f"Invalid request: {exc}"'),
        ("RuntimeError", "repr(exc)"),
    ],
)
def test_regressed_prediction_handler_fails(tmp_path: Path, catch: str, message: str) -> None:
    """Widen an actual catch without changing the route's response status."""
    path = API / "wellnessai.py"
    source = (
        path.read_text(encoding="utf-8")
        .replace("except UnknownScoreTypeError as exc:", f"except {catch} as exc:", 1)
        .replace("HTTPException(400, str(exc))", f"HTTPException(400, {message})", 1)
    )
    (tmp_path / path.name).write_text(source, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(GATE), str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 1
    assert "wellnessai.py:" in result.stdout
    assert "exc renders" in result.stdout


def test_error_translator_rejects_generic_exception(tmp_path: Path) -> None:
    """Check a response assembled outside the except clause."""
    path = API / "monitorcompat.py"
    source = path.read_text(encoding="utf-8").replace(
        "exc: MonitorLimitError | SessionNotFoundError", "exc: Exception"
    )
    (tmp_path / path.name).write_text(source, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(GATE), str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 1
    assert "exc renders Exception" in result.stdout


def test_colliding_bids_labels_explain_the_conflict_without_raw_ids(client: TestClient) -> None:
    """Send two distinct identifiers that resolve to the same identified BIDS label."""
    rows = [
        {
            "participant_id": participant,
            "session_id": "session",
            "timestamp": 1775642400.0 + index,
            "channels": {"Cz": 1.0},
        }
        for participant in ("p-1", "p_1")
        for index in range(2)
    ]
    response = client.post(
        "/api/v2/research-export/export",
        json={
            "format": "bids",
            "data_types": ["eeg"],
            "deidentification_level": "none",
            "data": {"eeg": rows},
        },
    )
    assert response.status_code == 400
    assert response.json() == {
        "detail": (
            "Invalid parameter: Two participants would both be exported as sub-p1; "
            "refusing to merge their recordings."
        )
    }
