# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Tests for Closed-Loop Ocular Routes & Real LSL Pupillometry
"""Real-application REST and live in-process ``pylsl`` tests for ocular sensorics."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pylsl
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.ocular import OcularLslSchemaError, capture_pupil_lsl_chunk
from fluctara.platform.auth import create_token
from fluctara.privacy.biometric_routes import BIOMETRIC_FIELD, is_biometric_name
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/closedloop/ocular"

_PUPIL_CORE_LABELS: tuple[str, ...] = (
    "confidence",
    "norm_pos_x",
    "norm_pos_y",
    "gaze_point_3d_x",
    "gaze_point_3d_y",
    "gaze_point_3d_z",
    "eye_center0_3d_x",
    "eye_center0_3d_y",
    "eye_center0_3d_z",
    "eye_center1_3d_x",
    "eye_center1_3d_y",
    "eye_center1_3d_z",
    "gaze_normal0_x",
    "gaze_normal0_y",
    "gaze_normal0_z",
    "gaze_normal1_x",
    "gaze_normal1_y",
    "gaze_normal1_z",
    "diameter0_2d",
    "diameter1_2d",
    "diameter0_3d",
    "diameter1_3d",
)


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Use isolated application and privacy-rights databases per test."""
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _client() -> TestClient:
    return TestClient(create_app())


def _grant_biometric(user_id: str) -> None:
    get_rights_store().record_grant(
        user_id,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


def _pupil_payload() -> dict[str, Any]:
    return {
        "baseline_pupil_mm": 4.0,
        "samples": [
            {
                "timestamp_s": i * 0.05,
                "gaze_azimuth_deg": 0.0,
                "gaze_elevation_deg": 0.0,
                "pupil_diameter_mm": 4.8,
                "confidence": 0.95,
            }
            for i in range(8)
        ],
    }


def _eog_payload() -> dict[str, Any]:
    fs_hz = 200.0
    t = np.arange(800, dtype=np.float64) / fs_hz
    veog = 220.0 * np.exp(-0.5 * ((t - 1.5) / 0.035) ** 2)
    heog = 60.0 / (1.0 + np.exp(np.clip(-(t - 2.8) / 0.008, -60.0, 60.0)))
    return {
        "veog_uv": veog.tolist(),
        "heog_uv": heog.tolist(),
        "sampling_rate_hz": fs_hz,
    }


def _attach_channels(info: pylsl.StreamInfo, channels: list[tuple[str, str | None]]) -> None:
    chans = info.desc().append_child("channels")
    for label, unit in channels:
        ch = chans.append_child("channel")
        ch.append_child_value("label", label)
        if unit is not None:
            ch.append_child_value("unit", unit)


def test_ocular_profiles_auth_biometric_gate_inventory_and_withdrawal() -> None:
    """Profiles require auth; POST routes enforce PUR-BIOMETRIC and expose fields to scanner."""
    assert BIOMETRIC_FIELD.match("veog_uv") is not None
    assert BIOMETRIC_FIELD.match("heog_uv") is not None
    assert BIOMETRIC_FIELD.match("pupil_diameter_mm") is not None
    assert is_biometric_name("veog_uv") is True
    assert is_biometric_name("pupil_diameter_mm") is True
    assert is_biometric_name("session_title") is False

    client = _client()
    assert client.get(f"{_BASE}/profiles").status_code == 401
    assert client.post(f"{_BASE}/pupillometry", json=_pupil_payload()).status_code == 401
    assert client.post(f"{_BASE}/eog", json=_eog_payload()).status_code == 401

    uid = "ocular-consent-user"
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    profiles = client.get(f"{_BASE}/profiles")
    assert profiles.status_code == 200
    items = {item["profile_id"]: item for item in profiles.json()["profiles"]}
    assert "pupil_labs_neon_200hz" not in items
    assert items["pupil_labs_core"]["qualification_status"] == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    assert items["gazepoint_gp3_hd"]["qualification_status"] == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    assert items["tobii_pro_fusion"]["qualification_status"] == "NOT_INTEGRATED"
    assert items["sr_research_eyelink"]["qualification_status"] == "NOT_INTEGRATED"
    assert all(
        item["video_persistence"] == "NONE_EPHEMERAL_NUMERICAL_ONLY" for item in items.values()
    )

    for path, body in (("/pupillometry", _pupil_payload()), ("/eog", _eog_payload())):
        refused = client.post(f"{_BASE}{path}", json=body)
        assert refused.status_code == 403
        detail = refused.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == "PUR-BIOMETRIC"
        assert detail["reason"] == "missing_grant"

    _grant_biometric(uid)
    pup_ok = client.post(f"{_BASE}/pupillometry", json=_pupil_payload())
    assert pup_ok.status_code == 200
    assert pup_ok.json()["mean_pupil_mm"] == pytest.approx(4.8)
    assert pup_ok.json()["tonic_pupil_dilation_index"] > 0.5
    assert "lc_ne_arousal_index" not in pup_ok.json()

    bad_ts = _pupil_payload()
    bad_ts["samples"][1]["timestamp_s"] = 0.0
    pup_bad = client.post(f"{_BASE}/pupillometry", json=bad_ts)
    assert pup_bad.status_code == 400
    assert pup_bad.json()["detail"] == (
        "Invalid pupillometry sample sequence or insufficient valid samples."
    )

    assert (
        client.post(
            f"{_BASE}/pupillometry", json={**_pupil_payload(), "video_frame": "x"}
        ).status_code
        == 422
    )

    eog_ok = client.post(f"{_BASE}/eog", json=_eog_payload())
    assert eog_ok.status_code == 200
    assert eog_ok.json()["blink_count"] == 1
    assert eog_ok.json()["saccade_count"] == 1
    assert eog_ok.json()["saccade_active_bin_fraction"] == pytest.approx(0.25)
    assert "rem_rapid_movement_density" not in eog_ok.json()

    bad_eog = {**_eog_payload(), "heog_uv": [0.0] * 10}
    eog_err = client.post(f"{_BASE}/eog", json=bad_eog)
    assert eog_err.status_code == 400
    assert eog_err.json()["detail"] == "Invalid periocular EOG waveforms or parameters."

    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert client.post(f"{_BASE}/pupillometry", json=_pupil_payload()).status_code == 403
    assert client.post(f"{_BASE}/eog", json=_eog_payload()).status_code == 403


def test_real_lsl_pupil_core_labelled_streams_and_neon_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real pylsl outlets verify Pupil Core 22-ch ingestion, SI scaling, and Neon 2-ch refusal."""
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        capture_pupil_lsl_chunk()
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)

    with pytest.raises(ValueError, match="max_samples"):
        capture_pupil_lsl_chunk(max_samples=2)
    with pytest.raises(ValueError, match="resolve_timeout_s"):
        capture_pupil_lsl_chunk(resolve_timeout_s=0.0)
    with pytest.raises(ValueError, match="stream_type"):
        capture_pupil_lsl_chunk(stream_type="   ")
    with pytest.raises(ValueError, match="No matching local LSL"):
        capture_pupil_lsl_chunk(stream_name=f"missing-{uuid.uuid4().hex}", resolve_timeout_s=0.05)

    def _feed(outlet: pylsl.StreamOutlet, stop: threading.Event, row: list[float]) -> None:
        while not stop.is_set():
            outlet.push_sample(row)
            time.sleep(0.005)

    # 1. Exact 22-channel Pupil Core (App-PupilLabs 37dedd64) Gaze outlet
    core_name = f"fluctara-pupil-core-{uuid.uuid4().hex[:8]}"
    core_info = pylsl.StreamInfo(
        name=core_name,
        type="Gaze",
        channel_count=len(_PUPIL_CORE_LABELS),
        nominal_srate=200.0,
        channel_format="float32",
        source_id=core_name,
    )
    _attach_channels(core_info, [(lab, None) for lab in _PUPIL_CORE_LABELS])
    core_outlet = pylsl.StreamOutlet(core_info)
    core_stop = threading.Event()
    core_row = [
        0.95,
        0.5,
        0.5,
        35.0,
        -3.0,
        500.0,
        20.0,
        10.0,
        25.0,
        -30.0,
        10.0,
        25.0,
        0.1,
        0.0,
        0.99,
        -0.1,
        0.0,
        0.99,
        30.0,
        31.0,
        4.5,
        4.6,
    ]
    t1 = threading.Thread(target=_feed, args=(core_outlet, core_stop, core_row), daemon=True)
    t1.start()
    try:
        res_core = capture_pupil_lsl_chunk(
            stream_name=core_name, max_samples=32, resolve_timeout_s=60.0, baseline_pupil_mm=4.0
        )
        assert res_core.mean_pupil_mm == pytest.approx(4.55, abs=0.05)
        assert res_core.tonic_pupil_dilation_index > 0.65
    finally:
        core_stop.set()
        t1.join(timeout=120)

    # 2. Unnamed labelled SI-metre stream resolved by unique stream_type
    unique_type = f"GazeLocal_{uuid.uuid4().hex[:8]}"
    unnamed_info = pylsl.StreamInfo(
        name=f"unnamed-{uuid.uuid4().hex[:8]}",
        type=unique_type,
        channel_count=4,
        nominal_srate=200.0,
        channel_format="float32",
        source_id=unique_type,
    )
    _attach_channels(
        unnamed_info,
        [
            ("gaze_azimuth_deg", "deg"),
            ("gaze_elevation_deg", "deg"),
            ("pupil_diameter", "m"),
            ("confidence", "1"),
        ],
    )
    unnamed_outlet = pylsl.StreamOutlet(unnamed_info)
    unnamed_stop = threading.Event()
    t2 = threading.Thread(
        target=_feed, args=(unnamed_outlet, unnamed_stop, [1.5, -0.5, 0.0032, 0.95]), daemon=True
    )
    t2.start()
    try:
        res_unnamed = capture_pupil_lsl_chunk(
            stream_name=None,
            stream_type=unique_type,
            max_samples=32,
            resolve_timeout_s=60.0,
            baseline_pupil_mm=4.0,
        )
        assert res_unnamed.mean_pupil_mm == pytest.approx(3.2, abs=0.05)
        assert res_unnamed.tonic_pupil_dilation_index < 0.5
    finally:
        unnamed_stop.set()
        t2.join(timeout=120)

    # 3. Pupil Labs Neon 2-ch pixel relay (pupil-labs/lsl-relay da699cf9) -> OcularLslSchemaError
    neon_name = f"fluctara-pupil-neon-{uuid.uuid4().hex[:8]}"
    neon_info = pylsl.StreamInfo(
        name=neon_name,
        type="Gaze",
        channel_count=2,
        nominal_srate=200.0,
        channel_format="float32",
        source_id=neon_name,
    )
    _attach_channels(neon_info, [("x", "pixels"), ("y", "pixels")])
    neon_outlet = pylsl.StreamOutlet(neon_info)
    with pytest.raises(OcularLslSchemaError, match="no physical millimetre pupil-diameter"):
        capture_pupil_lsl_chunk(stream_name=neon_name, resolve_timeout_s=60.0)
    del neon_outlet

    # 4. Unlabelled positional stream -> OcularLslSchemaError
    unlabelled_name = f"fluctara-pupil-unlabelled-{uuid.uuid4().hex[:8]}"
    unlabelled_outlet = pylsl.StreamOutlet(
        pylsl.StreamInfo(
            name=unlabelled_name,
            type="Gaze",
            channel_count=4,
            nominal_srate=100.0,
            channel_format="float32",
            source_id=unlabelled_name,
        )
    )
    with pytest.raises(OcularLslSchemaError, match="positional layouts are refused"):
        capture_pupil_lsl_chunk(stream_name=unlabelled_name, resolve_timeout_s=60.0)
    del unlabelled_outlet

    # 5. Validly labelled but silent stream -> ValueError (< 4 samples)
    silent_name = f"fluctara-pupil-silent-{uuid.uuid4().hex[:8]}"
    silent_info = pylsl.StreamInfo(
        name=silent_name,
        type="Gaze",
        channel_count=2,
        nominal_srate=100.0,
        channel_format="float32",
        source_id=silent_name,
    )
    _attach_channels(silent_info, [("pupil_diameter_mm", "mm"), ("confidence", "1")])
    silent_outlet = pylsl.StreamOutlet(silent_info)
    with pytest.raises(ValueError, match="Insufficient ocular LSL samples"):
        capture_pupil_lsl_chunk(stream_name=silent_name, resolve_timeout_s=0.15)
    del silent_outlet
