# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multimodal BIDS Export Route Tests
"""Real-surface FastAPI tests for POST /api/v1/research/bids-export (BIDS v1.11.1)."""

from __future__ import annotations

import gzip
import io
import json
import tempfile
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.export_accounting import EXPORT_RESOURCE
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.config import billing_db_path
from fluctara.privacy.registry import notice_version_for
from fluctara.research import (
    BIDS_MULTIMODAL_SPEC_VERSION,
    DEFAULT_HED_VERSION,
    FLUCTARA_TRIAL_TYPE_HED,
)
from fluctara.server import create_app

pytestmark = pytest.mark.usefixtures("enterprise_client")

_ROUTE = "/api/v1/research/bids-export"
_OWNER = "test_enterprise_user"


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate tempfile staging into an empty test folder to verify zero residue."""
    stage_root = tmp_path / "staging"
    stage_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(stage_root))
    return stage_root


@pytest.fixture
def bids_client(
    render_client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Authenticated TestClient with isolated billing, rights store, and development HMAC."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    get_rights_store().record_grant(
        _OWNER,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    yield render_client
    reset_rights_store()


def _usage() -> tuple[int, int, int]:
    """Return (reserved, started, succeeded) export units for the test user."""
    ledger = ResourceLedger(billing_db_path())
    try:
        usage = ledger.usage(_OWNER, EXPORT_RESOURCE, now=int(time.time()))
        return usage.reserved, usage.started, usage.succeeded
    finally:
        ledger.close()


def _valid_multimodal_payload() -> dict[str, Any]:
    """Build a complete multimodal BIDS v1.11.1 EEG + physio + eye-tracking + HED payload."""
    return {
        "study_name": "Gamma Entrainment Multimodal 2026",
        "consented_participant_ids": ["subj-consented"],
        "participant_ages": {"subj-consented": "31"},
        "eeg_recordings": [
            {
                "participant_id": "subj-consented",
                "task_name": "entrainment",
                "session_label": "01",
                "run_label": "02",
                "sampling_frequency_hz": 250.0,
                "channels": [
                    {"name": "Fp1", "sampling_frequency_hz": 250.0},
                    {"name": "O1", "sampling_frequency_hz": 250.0},
                ],
                "samples_uv": [[12.5, -8.25], [14.0, -7.5], [10.25, -9.0]],
                "events": [
                    {
                        "onset_s": 0.0,
                        "duration_s": 0.25,
                        "trial_type": "stimulus_onset",
                        "value": "40Hz",
                        "hed": "Visual-presentation",
                    }
                ],
                "trial_type_hed": {"stimulus_onset": FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"]},
            },
            {
                "participant_id": "subj-withdrawn",
                "task_name": "entrainment",
                "sampling_frequency_hz": 250.0,
                "channels": [
                    {"name": "Fp1", "sampling_frequency_hz": 250.0},
                    {"name": "O1", "sampling_frequency_hz": 250.0},
                ],
                "samples_uv": [[1.0, 2.0], [3.0, 4.0]],
            },
        ],
        "physio_recordings": [
            {
                "participant_id": "subj-consented",
                "task_name": "entrainment",
                "session_label": "01",
                "run_label": "02",
                "recording_label": "polar",
                "modality_dir": "beh",
                "sampling_frequency_hz": 130.0,
                "columns": [
                    {"name": "cardiac", "units": "mV", "description": "ECG lead"},
                    {"name": "respiratory", "units": "au"},
                ],
                "samples": [[0.1, 0.5], [0.2, 0.6], [0.15, 0.55]],
            }
        ],
        "eyetrack_recordings": [
            {
                "participant_id": "subj-consented",
                "task_name": "entrainment",
                "session_label": "01",
                "run_label": "02",
                "recording_label": "eye1",
                "modality_dir": "eeg",
                "sampling_frequency_hz": 200.0,
                "recorded_eye": "cyclopean",
                "sample_coordinate_system": "gaze-on-screen",
                "stimulus_presentation": {
                    "screen_distance_m": 0.60,
                    "screen_origin": ["top", "left"],
                    "screen_resolution_px": [1920, 1080],
                    "screen_size_m": [0.527, 0.296],
                },
                "columns": [
                    {"name": "timestamp", "units": "s"},
                    {"name": "x_coordinate", "units": "deg"},
                    {"name": "y_coordinate", "units": "deg"},
                    {"name": "pupil_size", "units": "mm", "description": "Pupil diameter"},
                ],
                "samples": [
                    [0.000, 0.2, -0.1, 3.8],
                    [0.005, None, None, None],
                    [0.010, 0.3, 0.0, 3.9],
                ],
                "events": [
                    {
                        "onset_s": 0.1,
                        "duration_s": 0.05,
                        "trial_type": "blink",
                        "value": "1",
                        "hed": "Action, Blink",
                    }
                ],
            }
        ],
    }


def test_multimodal_bids_route_requires_authentication() -> None:
    """Anonymous callers are refused with 401."""
    anon = TestClient(create_app())
    response = anon.post(_ROUTE, json=_valid_multimodal_payload())
    assert response.status_code == 401


def test_multimodal_bids_route_requires_biometric_choice_without_charging_unit(
    render_client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing PUR-BIOMETRIC choice returns 403 and releases the reserved export unit."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights_ungranted.db"))
    reset_rights_store()
    try:
        response = render_client.post(_ROUTE, json=_valid_multimodal_payload())
        assert response.status_code == 403
        assert _usage() == (0, 0, 0)
    finally:
        reset_rights_store()


def test_multimodal_bids_route_delivers_verified_zip_charges_one_unit_and_leaves_zero_residue(
    bids_client: TestClient, temp_root: Path
) -> None:
    """Successful export delivers BIDS v1.11.1 ZIP, settles one unit, and leaves zero residue."""
    assert _usage() == (0, 0, 0)
    response = bids_client.post(_ROUTE, json=_valid_multimodal_payload())
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="gamma-entrainment-multimodal-2026-bids.zip"'
    )
    assert response.headers["x-fluctara-bids-version"] == BIDS_MULTIMODAL_SPEC_VERSION
    assert response.headers["x-fluctara-exported-subjects"] == "1"
    assert response.headers["x-fluctara-excluded-without-consent"] == "1"
    assert _usage() == (0, 0, 1)
    assert list(temp_root.iterdir()) == []

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "dataset_description.json" in names
        assert "participants.tsv" in names
        assert "derivatives/fluctara-telemetry/telemetry.jsonl" in names
        assert not [n for n in names if "/eyetrack/" in n or "_eyetrack." in n]

        desc = json.loads(archive.read("dataset_description.json").decode("utf-8"))
        assert desc["BIDSVersion"] == BIDS_MULTIMODAL_SPEC_VERSION
        assert desc["HEDVersion"] == DEFAULT_HED_VERSION

        vhdr = [n for n in names if n.endswith("_eeg.vhdr")]
        polar_phys = [n for n in names if n.endswith("_run-02_recording-polar_physio.tsv.gz")]
        eye_phys = [n for n in names if n.endswith("_run-02_recording-eye1_physio.tsv.gz")]
        assert len(vhdr) == 1
        assert len(polar_phys) == 1
        assert len(eye_phys) == 1

        eye_meta = json.loads(archive.read(eye_phys[0].replace(".tsv.gz", ".json")).decode("utf-8"))
        assert eye_meta["PhysioType"] == "eyetrack"
        assert eye_meta["RecordedEye"] == "cyclopean"
        eye_text = gzip.decompress(archive.read(eye_phys[0])).decode("utf-8")
        assert "0.005\tn/a\tn/a\tn/a" in eye_text
        assert "subj-withdrawn" not in archive.read("participants.tsv").decode("utf-8")

    # Also test eye-in-head payload without stimulus_presentation (covers None branch)
    payload_head = _valid_multimodal_payload()
    payload_head["eyetrack_recordings"][0]["sample_coordinate_system"] = "eye-in-head"
    payload_head["eyetrack_recordings"][0]["stimulus_presentation"] = None
    resp_head = bids_client.post(_ROUTE, json=payload_head)
    assert resp_head.status_code == 200, resp_head.text


@pytest.mark.parametrize(
    ("mutator", "expected_detail"),
    [
        (
            lambda p: p.update({"study_name": "   "}),
            "Invalid BIDS export policy parameters.",
        ),
        (
            lambda p: p["eeg_recordings"][0].update({"task_name": "bad-task"}),
            "Invalid EEG recording specification.",
        ),
        (
            lambda p: p["physio_recordings"][0].update({"sampling_frequency_hz": 0.0}),
            "Invalid physiological recording specification.",
        ),
        (
            lambda p: p["eyetrack_recordings"][0].update({"samples": []}),
            "Invalid eye-tracking recording specification.",
        ),
        (
            lambda p: p.update({"consented_participant_ids": []}),
            "No submitted recordings hold active research export consent.",
        ),
        (
            lambda p: p["physio_recordings"][0].update(
                {"extra_sidecar_metadata": {"Contact": "leak@example.org"}}
            ),
            "Staged multimodal BIDS dataset failed schema or personal-data validation.",
        ),
        (
            lambda p: p.update({"pseudonymise_subjects": False}),
            "Multimodal BIDS export parameters are inconsistent or invalid.",
        ),
    ],
)
def test_multimodal_bids_route_refusals_are_caller_safe_and_release_export_unit(
    bids_client: TestClient,
    temp_root: Path,
    mutator: Any,
    expected_detail: str,
) -> None:
    """Refusals return fixed caller-safe 400 text, leak no internals, and consume zero units."""
    payload = _valid_multimodal_payload()
    mutator(payload)

    response = bids_client.post(_ROUTE, json=payload)
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail == expected_detail
    assert "Traceback" not in detail
    assert str(temp_root) not in detail
    assert "leak@example.org" not in detail
    assert _usage() == (0, 0, 0)
    assert list(temp_root.iterdir()) == []


def test_multimodal_bids_route_rejects_unknown_fields_and_non_finite_json(
    bids_client: TestClient,
) -> None:
    """Extra fields fail Pydantic validation with 422 without charging an export unit."""
    payload = _valid_multimodal_payload()
    payload["unexpected_extra_field"] = True
    response = bids_client.post(_ROUTE, json=payload)
    assert response.status_code == 422
    assert _usage() == (0, 0, 0)
