# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optical fNIRS LSL and HTTP Route Integration Tests
"""Real-surface pylsl StreamOutlet and FastAPI TestClient tests for /api/v1/optical."""

from __future__ import annotations

import io
import json
import math
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pylsl
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.export_accounting import EXPORT_RESOURCE
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.billing.resource_ledger import ResourceLedger
from fluctara.config import billing_db_path
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.optical import (
    capture_optical_lsl_chunk,
    convert_lsl_samples_to_mbll,
    read_snirf,
)
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import notice_version_for
from fluctara.server import create_app
from tests.paid_membership import join_plan

_OWNER = "test_user"


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point tempfile staging to an isolated empty test folder."""
    stage_root = tmp_path / "staging"
    stage_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(stage_root))
    return stage_root


@pytest.fixture
def optical_client(
    render_client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Authenticated Pro member with isolated billing and rights stores."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    join_plan(_OWNER)
    yield render_client
    reset_rights_store()


def _grant_biometric() -> None:
    get_rights_store().record_grant(
        _OWNER,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _usage() -> tuple[int, int, int]:
    ledger = ResourceLedger(billing_db_path())
    try:
        usage = ledger.usage(_OWNER, EXPORT_RESOURCE, now=int(time.time()))
        return usage.reserved, usage.started, usage.succeeded
    finally:
        ledger.close()


def _valid_snirf_tags(subject_id: str) -> dict[str, str]:
    return {
        "SubjectID": subject_id,
        "MeasurementDate": "2026-12-06",
        "MeasurementTime": "12:00:00Z",
        "LengthUnit": "mm",
        "TimeUnit": "s",
        "FrequencyUnit": "Hz",
    }


def _valid_bids_nirs_payload() -> dict[str, Any]:
    return {
        "study_name": "Frontal Optical Study 2026",
        "consented_participant_ids": ["opt-consented"],
        "participant_ages": {"opt-consented": "28"},
        "recordings": [
            {
                "participant_id": "opt-consented",
                "task_name": "attention",
                "session_label": "01",
                "run_label": "01",
                "sampling_frequency_hz": 10.0,
                "wavelengths_nm": [760.0, 850.0],
                "source_pos_3d": [[0.0, 0.0, 0.0]],
                "detector_pos_3d": [[30.0, 0.0, 0.0]],
                "source_labels": ["S1"],
                "detector_labels": ["D1"],
                "time_s": [0.0, 0.1, 0.2],
                "data_time_series": [[1.0, 1.0], [0.98, 0.99], [0.96, 0.97]],
                "measurement_list": [
                    {"source_index": 1, "detector_index": 1, "wavelength_index": 1},
                    {"source_index": 1, "detector_index": 1, "wavelength_index": 2},
                ],
                "metadata_tags": _valid_snirf_tags("opt-consented"),
                "stimuli": [{"name": "cue", "data": [[0.1, 0.1, 1.0]]}],
                "events": [{"onset_s": 0.1, "duration_s": 0.1, "trial_type": "cue", "value": "1"}],
            },
            {
                "participant_id": "opt-withdrawn",
                "task_name": "attention",
                "sampling_frequency_hz": 10.0,
                "wavelengths_nm": [760.0, 850.0],
                "source_pos_3d": [[0.0, 0.0, 0.0]],
                "detector_pos_3d": [[30.0, 0.0, 0.0]],
                "source_labels": ["S1"],
                "detector_labels": ["D1"],
                "time_s": [0.0, 0.1],
                "data_time_series": [[1.0, 1.0], [0.99, 0.99]],
                "measurement_list": [
                    {"source_index": 1, "detector_index": 1, "wavelength_index": 1},
                    {"source_index": 1, "detector_index": 1, "wavelength_index": 2},
                ],
                "metadata_tags": _valid_snirf_tags("opt-withdrawn"),
            },
        ],
    }


def test_optical_lsl_real_outlet_capture_mbll_and_refusals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real pylsl.StreamOutlet optical stream captures clock-corrected frames into MBLL."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
    monkeypatch.delenv("FLUCTARA_ALLOW_LOCAL_HARDWARE", raising=False)
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        capture_optical_lsl_chunk()

    monkeypatch.setenv("FLUCTARA_PRODUCTION", "0")
    with pytest.raises(ValueError, match="min_samples"):
        capture_optical_lsl_chunk(min_samples=0)
    with pytest.raises(ValueError, match="timeouts"):
        capture_optical_lsl_chunk(resolve_timeout_s=0.0)
    with pytest.raises(ValueError, match="No LSL stream found"):
        capture_optical_lsl_chunk(
            stream_name="no-such-optical-stream",
            stream_type="NIRS_MISSING_TEST",
            resolve_timeout_s=0.1,
        )

    stream_type = f"NIRS_{time.time_ns()}"
    stream_name = f"FluctaraOptTest-{time.time_ns()}"
    info = pylsl.StreamInfo(stream_name, stream_type, 2, 20.0, "float32", f"uid-{stream_name}")
    outlet = pylsl.StreamOutlet(info)
    stop = threading.Event()

    def _feed(out: Any) -> None:
        idx = 0
        while not stop.is_set():
            out.push_sample([1.0 - 0.005 * (idx % 4), 1.0 - 0.003 * (idx % 4)])
            idx += 1
            time.sleep(0.02)

    feeder = threading.Thread(target=_feed, args=(outlet,), daemon=True)
    feeder.start()
    try:
        samples = capture_optical_lsl_chunk(
            stream_name=stream_name,
            stream_type=stream_type,
            min_samples=4,
            resolve_timeout_s=60.0,
            pull_timeout_s=0.15,
            max_wait_s=60.0,
        )
        unnamed_samples = capture_optical_lsl_chunk(
            stream_name=None,
            stream_type=stream_type,
            min_samples=2,
            resolve_timeout_s=60.0,
            pull_timeout_s=0.15,
            max_wait_s=60.0,
        )
    finally:
        stop.set()
        feeder.join(timeout=120)
        del outlet

    assert len(samples) >= 4
    assert len(unnamed_samples) >= 2
    assert all(len(s.channels) == 2 for s in samples)
    mbll = convert_lsl_samples_to_mbll(samples, wavelengths_nm=(760.0, 850.0), separation_mm=30.0)
    assert len(mbll.hbo2_umol_l) == len(samples)

    nan_name = f"FluctaraOptNan-{time.time_ns()}"
    nan_outlet = pylsl.StreamOutlet(
        pylsl.StreamInfo(nan_name, "NIRS", 2, 20.0, "float32", f"uid-{nan_name}")
    )
    stop_nan = threading.Event()

    def _feed_nan(out: Any) -> None:
        while not stop_nan.is_set():
            out.push_sample([math.nan, 1.0])
            time.sleep(0.02)

    t_nan = threading.Thread(target=_feed_nan, args=(nan_outlet,), daemon=True)
    t_nan.start()
    try:
        with pytest.raises(ValueError, match="non-finite"):
            capture_optical_lsl_chunk(
                stream_name=nan_name,
                stream_type="NIRS",
                min_samples=1,
                resolve_timeout_s=60.0,
                pull_timeout_s=0.15,
                max_wait_s=60.0,
            )
    finally:
        stop_nan.set()
        t_nan.join(timeout=120)
        del nan_outlet

    silent_name = f"FluctaraOptSilent-{time.time_ns()}"
    silent_outlet = pylsl.StreamOutlet(
        pylsl.StreamInfo(silent_name, "NIRS", 2, 20.0, "float32", f"uid-{silent_name}")
    )
    try:
        with pytest.raises(ValueError, match="expected at least 3"):
            capture_optical_lsl_chunk(
                stream_name=silent_name,
                stream_type="NIRS",
                min_samples=3,
                resolve_timeout_s=0.4,
                pull_timeout_s=0.05,
                max_wait_s=0.15,
            )
    finally:
        del silent_outlet


def test_optical_profiles_and_mbll_route_auth_privacy_and_regression(
    optical_client: TestClient,
) -> None:
    """Profiles endpoint is public; MBLL enforces auth, PUR-BIOMETRIC, and scalp regression."""
    profiles_resp = optical_client.get("/api/v1/optical/profiles")
    assert profiles_resp.status_code == 200
    body = profiles_resp.json()
    assert body["authority"] == "catalogue_only"
    assert len(body["profiles"]) == 6

    mbll_payload = {
        "wavelengths_nm": [760.0, 850.0],
        "intensities": [[1.0, 1.0], [0.98, 0.99], [0.96, 0.97], [0.99, 0.995]],
        "separation_mm": 30.0,
        "short_hbo2_channels": [[0.0, 0.2, 0.4, 0.1]],
        "short_hbr_channels": [[0.0, -0.1, -0.2, -0.05]],
        "short_separations_mm": [8.0],
    }

    anon = TestClient(create_app())
    assert anon.post("/api/v1/optical/mbll", json=mbll_payload).status_code == 401

    no_choice = optical_client.post("/api/v1/optical/mbll", json=mbll_payload)
    assert no_choice.status_code == 403

    _grant_biometric()
    ok = optical_client.post("/api/v1/optical/mbll", json=mbll_payload)
    assert ok.status_code == 200, ok.text
    res = ok.json()
    assert res["short_separation_regressed"] is True
    assert len(res["hbo2_umol_l"]) == 4
    assert len(res["hbt_umol_l"]) == 4

    plain = optical_client.post(
        "/api/v1/optical/mbll",
        json={"wavelengths_nm": [760.0, 850.0], "intensities": [[1.0, 1.0], [0.98, 0.99]]},
    )
    assert plain.status_code == 200
    assert plain.json()["short_separation_regressed"] is False

    bad = optical_client.post(
        "/api/v1/optical/mbll",
        json={"wavelengths_nm": [760.0, 760.0], "intensities": [[1.0, 1.0]]},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"] == "Invalid optical MBLL or short-separation parameters."


def test_optical_bids_nirs_export_route_503_when_h5py_absent(
    optical_client: TestClient,
    temp_root: Path,
    tmp_path: Path,
) -> None:
    """Check authentication and consent, then refuse export without charging the account."""
    from tests.device_driver_installation import check_installation

    anon = TestClient(create_app())
    assert (
        anon.post("/api/v1/optical/bids-nirs-export", json=_valid_bids_nirs_payload()).status_code
        == 401
    )

    assert _usage() == (0, 0, 0)
    no_choice = optical_client.post(
        "/api/v1/optical/bids-nirs-export", json=_valid_bids_nirs_payload()
    )
    assert no_choice.status_code == 403
    assert _usage() == (0, 0, 0)

    _grant_biometric()
    check_installation(
        tmp_path,
        "absent",
        __file__,
        driver="h5py",
        TMPDIR=str(temp_root),
        TEMP=str(temp_root),
        TMP=str(temp_root),
    )
    assert _usage() == (0, 0, 0)
    assert list(temp_root.iterdir()) == []


def test_optical_bids_nirs_export_route_zip_accounting_and_refusals(
    optical_client: TestClient, temp_root: Path, tmp_path: Path
) -> None:
    """BIDS-NIRS route streams verified SNIRF ZIP, settles 1 unit, and refuses safely."""
    _grant_biometric()
    assert _usage() == (0, 0, 0)
    resp = optical_client.post("/api/v1/optical/bids-nirs-export", json=_valid_bids_nirs_payload())
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    assert (
        resp.headers["content-disposition"]
        == 'attachment; filename="frontal-optical-study-2026-bids-nirs.zip"'
    )
    assert resp.headers["x-fluctara-bids-version"] == "1.9.0"
    assert resp.headers["x-fluctara-exported-subjects"] == "1"
    assert resp.headers["x-fluctara-excluded-without-consent"] == "1"
    assert _usage() == (0, 0, 1)
    assert list(temp_root.iterdir()) == []

    with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
        names = set(archive.namelist())
        snirf_members = [n for n in names if n.endswith("_nirs.snirf")]
        optode_members = [n for n in names if n.endswith("_optodes.tsv")]
        coord_members = [n for n in names if n.endswith("_coordsystem.json")]
        assert len(snirf_members) == 1
        assert len(optode_members) == 1
        assert len(coord_members) == 1
        assert "_task-" not in optode_members[0] and "_run-" not in optode_members[0]
        assert "_run-" not in coord_members[0]
        assert "dataset_description.json" in names
        assert "participants.tsv" in names
        extracted_snirf = tmp_path / "extracted.snirf"
        extracted_snirf.write_bytes(archive.read(snirf_members[0]))
        loaded = read_snirf(extracted_snirf)
        assert loaded.wavelengths_nm == (760.0, 850.0)
        assert loaded.metadata_tags["SubjectID"].startswith("sub-")
        assert loaded.metadata_tags["MeasurementTime"] == "12:00:00Z"
        assert "opt-withdrawn" not in archive.read("participants.tsv").decode("utf-8")
        desc = json.loads(archive.read("dataset_description.json").decode("utf-8"))
        assert desc["BIDSVersion"] == "1.9.0"

    refusal_cases: tuple[tuple[Callable[[dict[str, Any]], Any], str], ...] = (
        (lambda p: p.update({"study_name": "   "}), "Invalid BIDS-NIRS policy parameters."),
        (
            lambda p: p["recordings"][0].update({"task_name": "bad-task"}),
            "Invalid optical fNIRS recording specification.",
        ),
        (
            lambda p: p["recordings"][0]["metadata_tags"].pop("MeasurementTime"),
            "Invalid optical fNIRS recording specification.",
        ),
        (
            lambda p: p.update({"consented_participant_ids": []}),
            "No submitted optical recordings hold active research export consent.",
        ),
        (
            lambda p: p["recordings"][0].update(
                {"extra_sidecar_metadata": {"Contact": "leak@example.org"}}
            ),
            "Staged BIDS-NIRS dataset failed schema or personal-data validation.",
        ),
        (
            lambda p: p.update({"pseudonymise_subjects": False}),
            "BIDS-NIRS export parameters are inconsistent or invalid.",
        ),
    )
    for mutator, expected_detail in refusal_cases:
        bad_payload = _valid_bids_nirs_payload()
        mutator(bad_payload)
        r = optical_client.post("/api/v1/optical/bids-nirs-export", json=bad_payload)
        assert r.status_code == 400
        assert r.json()["detail"] == expected_detail
        assert str(temp_root) not in r.json()["detail"]
        assert "leak@example.org" not in r.json()["detail"]
        assert list(temp_root.iterdir()) == []
    assert _usage() == (0, 0, 1)


if __name__ == "__main__":
    from fluctara.api.v1.optical import get_optical_profiles
    from tests.device_driver_installation import absent_package_folder

    folder = absent_package_folder("h5py")
    assert Path(tempfile.gettempdir()).samefile(folder / "staging")
    assert Path(billing_db_path()).samefile(folder / "billing.db")
    with closing(TestClient(create_app())) as member:
        assert len(get_optical_profiles()["profiles"]) == 6
        assert member.get("/health").status_code == 200
        assert member.get("/api/v1/optical/profiles").status_code == 401
        member.headers["Authorization"] = f"Bearer {create_token(_OWNER, get_auth_secret())}"
        assert member.get("/api/v1/optical/profiles").status_code == 200
        assert _usage() == (0, 0, 0)
        unavailable = member.post(
            "/api/v1/optical/bids-nirs-export", json=_valid_bids_nirs_payload()
        )
        assert unavailable.status_code == 503, unavailable.status_code
        assert "h5py" in unavailable.json()["detail"]
        assert _usage() == (0, 0, 0)
    reset_rights_store()
