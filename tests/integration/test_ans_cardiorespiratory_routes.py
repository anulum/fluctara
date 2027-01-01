# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Tests for ANS Cardiorespiratory Routes
"""Real-application integration tests for ``/api/v1/ans/cardiorespiratory/*``."""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.biometric_routes import BIOMETRIC_FIELD, is_biometric_name
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/ans/cardiorespiratory"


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


def _rip_payload(phase_deg: float = 90.0) -> dict[str, Any]:
    fs_hz = 20.0
    t = np.arange(400, dtype=np.float64) / fs_hz
    thoracic = 2.0 * np.sin(2.0 * math.pi * 0.25 * t + math.radians(phase_deg))
    abdominal = np.sin(2.0 * math.pi * 0.25 * t)
    return {
        "thoracic": thoracic.tolist(),
        "abdominal": abdominal.tolist(),
        "sampling_rate_hz": fs_hz,
        "ribcage_weight": 0.8,
        "abdomen_weight": 0.2,
    }


def _scg_ppg_payload() -> dict[str, Any]:
    # Exact 60 ms R-AO, 250 ms PAT, 190 ms true vascular PTT beat vector
    fs_hz = 1000.0
    n = 2500
    t = np.arange(n, dtype=np.float64) / fs_hz
    r_peaks = [0.5, 1.5]
    scg = np.zeros(n, dtype=np.float64)
    ppg = np.zeros(n, dtype=np.float64)
    for t_r in r_peaks:
        scg += 0.5 * np.exp(-0.5 * ((t - (t_r + 0.060)) / 0.005) ** 2)
        rise = np.clip((t - (t_r + 0.250)) / 0.080, 0.0, 1.0)
        decay = np.exp(-np.maximum(0.0, t - (t_r + 0.330)) / 0.120)
        ppg += np.where(t >= t_r + 0.250, rise * decay, 0.0)
    return {
        "ecg_r_peak_times_s": r_peaks,
        "sampling_rate_hz": fs_hz,
        "scg_z_g": scg.tolist(),
        "ppg_signal": ppg.tolist(),
    }


def test_capnography_advice_preserves_distinct_readings_and_the_returned_limit() -> None:
    """Do not round a value up to its threshold or advise a faster pace than was requested."""
    client = _client()
    uid = "cardio-advice-user"
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    _grant_biometric(uid)

    for threshold in (30.0, 29.991):
        response = client.post(
            f"{_BASE}/capnography-guard",
            json={"requested_bpm": 3.997, "etco2_mmhg": 29.99, "threshold_mmhg": threshold},
        )
        assert response.status_code == 200
        decision = response.json()["guard"]
        assert decision["guard_triggered"] is True
        assert decision["effective_bpm"] == decision["requested_bpm"] == 3.997
        assert "29.99 mmHg" in decision["reason"]
        assert f"{threshold} mmHg" in decision["reason"]
        assert "3.997" in decision["reason"]
        assert "advisory" in decision["reason"]

    boundary = client.post(
        f"{_BASE}/capnography-guard", json={"requested_bpm": 8.0, "etco2_mmhg": 30.0}
    )
    assert boundary.status_code == 200
    assert boundary.json()["guard"]["guard_triggered"] is False
    assert boundary.json()["guard"]["effective_bpm"] == 8.0


def test_cardiorespiratory_routes_auth_biometric_gate_and_withdrawal() -> None:
    """Verify auth, honest profile status, PUR-BIOMETRIC gating, routes, and withdrawal."""
    for field in (
        "thoracic",
        "abdominal",
        "etco2_mmhg",
        "co2_mmhg",
        "ecg_r_peak_times_s",
        "scg_z_g",
        "ppg_signal",
    ):
        assert BIOMETRIC_FIELD.match(field) is not None
        assert is_biometric_name(field) is True

    client = _client()
    rip = _rip_payload(90.0)
    capno = {"requested_bpm": 10.0, "etco2_mmhg": 26.0}
    both_payload = _scg_ppg_payload()

    # 1. Anonymous callers rejected with 401
    assert client.get(f"{_BASE}/profiles").status_code == 401
    assert client.post(f"{_BASE}/rip", json=rip).status_code == 401
    assert client.post(f"{_BASE}/capnography-guard", json=capno).status_code == 401
    assert client.post(f"{_BASE}/scg-ptt", json=both_payload).status_code == 401

    # 2. Authenticated without PUR-BIOMETRIC: profiles readable, biometric POSTs return 403
    uid = "cardio-consent-user"
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"

    profiles_resp = client.get(f"{_BASE}/profiles")
    assert profiles_resp.status_code == 200
    body = profiles_resp.json()
    assert len(body["rip_profiles"]) == 4
    assert all(p["qualification_status"] == "NOT_INTEGRATED" for p in body["rip_profiles"])
    assert len(body["capnography_profiles"]) == 3
    assert all(p["qualification_status"] == "NOT_INTEGRATED" for p in body["capnography_profiles"])
    bcg = {p["profile_id"]: p for p in body["bcg_profiles"]}
    assert bcg["local_lan_json_bcg"]["qualification_status"] == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    assert bcg["emfit_qs_bcg"]["qualification_status"] == "NOT_INTEGRATED"

    for path, payload in (
        ("/rip", rip),
        ("/capnography-guard", capno),
        ("/scg-ptt", both_payload),
    ):
        refused = client.post(f"{_BASE}{path}", json=payload)
        assert refused.status_code == 403
        detail = refused.json()["detail"]
        assert detail["code"] == "privacy_choice_required"
        assert detail["purpose"] == "PUR-BIOMETRIC"
        assert detail["reason"] == "missing_grant"

    # 3. Grant PUR-BIOMETRIC and exercise all three endpoints + caller-safe 400/422 refusals
    _grant_biometric(uid)

    rip_ok = client.post(f"{_BASE}/rip", json=rip)
    assert rip_ok.status_code == 200
    rip_body = rip_ok.json()
    assert 88.0 <= rip_body["phase_angle_deg"] <= 92.0
    assert "weighted_rip_sum" in rip_body
    assert "tidal_volume_sum" not in rip_body
    th_arr = np.asarray(rip["thoracic"], dtype=np.float64)
    ab_arr = np.asarray(rip["abdominal"], dtype=np.float64)
    expected_sum = 0.8 * (th_arr - np.mean(th_arr)) + 0.2 * (ab_arr - np.mean(ab_arr))
    np.testing.assert_allclose(rip_body["weighted_rip_sum"], expected_sum, rtol=1e-6, atol=1e-6)

    rip_flat = client.post(
        f"{_BASE}/rip",
        json={"thoracic": [1.0] * 16, "abdominal": [2.0] * 16, "sampling_rate_hz": 20.0},
    )
    assert rip_flat.status_code == 400
    assert rip_flat.json()["detail"] == "Invalid dual-band RIP waveforms or parameters."
    assert client.post(f"{_BASE}/rip", json={**rip, "unexpected": 1}).status_code == 422

    t_co2 = np.arange(400, dtype=np.float64) / 20.0
    hypocapnic_wave = (0.5 + 25.5 * np.maximum(0.0, np.sin(2.0 * math.pi * 0.25 * t_co2))).tolist()
    capno_wave = client.post(
        f"{_BASE}/capnography-guard",
        json={"requested_bpm": 12.0, "co2_mmhg": hypocapnic_wave, "sampling_rate_hz": 20.0},
    )
    assert capno_wave.status_code == 200
    cw_body = capno_wave.json()
    assert cw_body["capnography"]["etco2_mmhg"] < 30.0
    assert cw_body["guard"]["guard_triggered"] is True
    assert cw_body["guard"]["effective_bpm"] == pytest.approx(6.0)
    assert "advisory" in cw_body["guard"]["reason"]

    capno_scalar = client.post(
        f"{_BASE}/capnography-guard",
        json={"requested_bpm": 8.0, "etco2_mmhg": 37.5},
    )
    assert capno_scalar.status_code == 200
    assert capno_scalar.json()["capnography"] is None
    assert capno_scalar.json()["guard"]["guard_triggered"] is False

    assert (
        client.post(
            f"{_BASE}/capnography-guard",
            json={"requested_bpm": 8.0, "co2_mmhg": hypocapnic_wave},
        ).status_code
        == 400
    )
    assert client.post(f"{_BASE}/capnography-guard", json={"requested_bpm": 8.0}).status_code == 400
    bad_wave = client.post(
        f"{_BASE}/capnography-guard",
        json={"requested_bpm": 8.0, "co2_mmhg": [-5.0] + [20.0] * 15, "sampling_rate_hz": 20.0},
    )
    assert bad_wave.status_code == 400
    assert bad_wave.json()["detail"] == "Invalid capnography waveform samples or sampling rate."

    both_resp = client.post(f"{_BASE}/scg-ptt", json=both_payload)
    assert both_resp.status_code == 200
    both_body = both_resp.json()
    assert both_body["scg_r_ao"]["median_r_ao_ms"] == pytest.approx(60.0, abs=0.5)
    assert both_body["pat"]["median_pat_ms"] == pytest.approx(250.0, abs=1.0)
    assert both_body["ptt"]["median_ptt_ms"] == pytest.approx(190.0, abs=1.0)
    assert "scg_pep" not in both_body

    scg_only = client.post(
        f"{_BASE}/scg-ptt",
        json={k: v for k, v in both_payload.items() if k != "ppg_signal"},
    )
    assert scg_only.status_code == 200
    assert scg_only.json()["scg_r_ao"] is not None
    assert scg_only.json()["pat"] is None
    assert scg_only.json()["ptt"] is None

    ppg_only = client.post(
        f"{_BASE}/scg-ptt",
        json={k: v for k, v in both_payload.items() if k != "scg_z_g"},
    )
    assert ppg_only.status_code == 200
    assert ppg_only.json()["scg_r_ao"] is None
    assert ppg_only.json()["pat"] is not None
    assert ppg_only.json()["ptt"] is None

    assert (
        client.post(
            f"{_BASE}/scg-ptt",
            json={"ecg_r_peak_times_s": [0.5], "sampling_rate_hz": 200.0},
        ).status_code
        == 400
    )
    bad_r = client.post(
        f"{_BASE}/scg-ptt",
        json={**both_payload, "ecg_r_peak_times_s": [1.5, 0.5]},
    )
    assert bad_r.status_code == 400
    assert bad_r.json()["detail"] == "Invalid SCG/PPG waveform or unpaired ECG R-peaks."

    # 4. Withdraw PUR-BIOMETRIC -> all three biometric POST routes immediately return 403
    assert client.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC").json() == {
        "withdrawn": True
    }
    assert client.post(f"{_BASE}/rip", json=rip).status_code == 403
    assert client.post(f"{_BASE}/capnography-guard", json=capno).status_code == 403
    assert client.post(f"{_BASE}/scg-ptt", json=both_payload).status_code == 403
