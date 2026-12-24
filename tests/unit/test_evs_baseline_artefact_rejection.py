# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EVS baseline artefact rejection parity tests
"""Real-surface tests for EVS baseline artefact rejection across Python, REST and WebSocket."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.evs.scorer import EVSScorer
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

if TYPE_CHECKING:
    from fluctara_engine import _EVSBaseline


def _alpha(n: int, sr: float = 256.0, amplitude: float = 20.0) -> list[float]:
    """Generate a clean 10 Hz alpha sinusoid in microvolts."""
    return [amplitude * math.sin(2.0 * math.pi * 10.0 * i / sr) for i in range(n)]


def _inject_blink(samples: list[float], start: int, width: int, peak_uv: float) -> list[float]:
    """Overlay a smooth half-sine eye-blink pulse onto a copy of ``samples``."""
    out = list(samples)
    for k in range(width):
        out[start + k] += peak_uv * math.sin(math.pi * k / width)
    return out


def _baseline(scorer: EVSScorer, samples: list[float]) -> _EVSBaseline | None:
    """Collect ``samples`` into ``scorer`` and finalise the baseline."""
    scorer.start_baseline()
    for v in samples:
        scorer.add_baseline_sample(v)
    return scorer.finalize_baseline()


def test_clean_baseline_unchanged_and_reports_zero_rejections() -> None:
    """A clean multi-window baseline matches the unfiltered single-window power."""
    scorer = EVSScorer(sample_rate=256.0, window_seconds=1.0, update_interval_ms=100)
    assert scorer.last_baseline_report() is None

    clean_bp = _baseline(scorer, _alpha(1280, amplitude=20.0))
    assert clean_bp is not None
    assert scorer.has_baseline
    report = scorer.last_baseline_report()
    assert report == {
        "evaluated_windows": 9,
        "accepted_windows": 9,
        "rejected_windows": 0,
        "accepted": True,
        "refusal_reason": None,
    }

    single = EVSScorer(sample_rate=256.0, window_seconds=1.0, update_interval_ms=100)
    ref_bp = _baseline(single, _alpha(256, amplitude=20.0))
    assert ref_bp is not None
    assert clean_bp["alpha"] == pytest.approx(ref_bp["alpha"], rel=1e-12)
    assert clean_bp["delta"] == pytest.approx(ref_bp["delta"], abs=1e-12)


def test_injected_blink_and_kurtosis_transient_match_clean_baseline() -> None:
    """High-amplitude blinks and sub-threshold impulsive blinks are rejected from the baseline."""
    clean = _alpha(1280, amplitude=20.0)
    clean_bp = _baseline(
        EVSScorer(sample_rate=256.0, window_seconds=1.0, update_interval_ms=100),
        clean,
    )
    assert clean_bp is not None

    # 1. Classic 300 uV blink (exceeds both amplitude and kurtosis criteria).
    with_blink = _inject_blink(clean, start=620, width=40, peak_uv=300.0)
    blink_scorer = EVSScorer(sample_rate=256.0, window_seconds=1.0, update_interval_ms=100)
    blink_bp = _baseline(blink_scorer, with_blink)
    assert blink_bp is not None
    blink_rep = blink_scorer.last_baseline_report()
    assert blink_rep is not None
    assert blink_rep["accepted"] is True
    assert blink_rep["evaluated_windows"] == 9
    assert blink_rep["rejected_windows"] >= 1
    assert blink_rep["accepted_windows"] + blink_rep["rejected_windows"] == 9
    assert blink_rep["refusal_reason"] is None
    assert blink_bp["alpha"] == pytest.approx(clean_bp["alpha"], rel=1e-9)
    assert blink_bp["delta"] == pytest.approx(clean_bp["delta"], abs=1e-9)

    # 2. Sub-threshold impulsive transient (110 uV, 150 ms in 8 s): p-p < 150 uV, kurtosis > 5.
    long_clean = _alpha(6144, amplitude=20.0)
    long_ref = _baseline(EVSScorer(), long_clean)
    assert long_ref is not None
    with_kurt = _inject_blink(long_clean, start=5500, width=38, peak_uv=110.0)
    kurt_scorer = EVSScorer()
    kurt_bp = _baseline(kurt_scorer, with_kurt)
    assert kurt_bp is not None
    kurt_rep = kurt_scorer.last_baseline_report()
    assert kurt_rep == {
        "evaluated_windows": 5,
        "accepted_windows": 4,
        "rejected_windows": 1,
        "accepted": True,
        "refusal_reason": None,
    }
    assert kurt_bp["alpha"] == pytest.approx(long_ref["alpha"], rel=1e-9)
    assert kurt_bp["delta"] == pytest.approx(long_ref["delta"], abs=1e-9)

    # 3. Configurable artifact_threshold_uv parity between Python wrapper and Rust engine.
    tight = EVSScorer(
        sample_rate=256.0,
        window_seconds=1.0,
        update_interval_ms=100,
        artifact_threshold_uv=30.0,
    )
    assert _baseline(tight, _alpha(512, amplitude=20.0)) is None
    tight_rep = tight.last_baseline_report()
    assert tight_rep is not None
    assert tight_rep["accepted"] is False
    assert tight_rep["rejected_windows"] == tight_rep["evaluated_windows"]


def test_mostly_artefactual_baseline_is_refused_and_preserves_prior_baseline() -> None:
    """A baseline with fewer than half clean windows is refused with a caller-safe reason."""
    scorer = EVSScorer(sample_rate=256.0, window_seconds=1.0, update_interval_ms=100)
    initial = _baseline(scorer, _alpha(512, amplitude=15.0))
    assert initial is not None

    mostly_bad = _alpha(768, amplitude=20.0)
    for pos in (300, 450, 600, 720):
        mostly_bad[pos] = 250.0
    assert _baseline(scorer, mostly_bad) is None
    rep = scorer.last_baseline_report()
    assert rep is not None
    assert rep["accepted"] is False
    assert rep["evaluated_windows"] == 5
    assert rep["accepted_windows"] * 2 < rep["evaluated_windows"]
    assert rep["rejected_windows"] >= 3
    assert isinstance(rep["refusal_reason"], str)
    assert "too few clean windows" in rep["refusal_reason"]
    assert scorer.has_baseline

    # Short artefactual baseline on a fresh scorer stays without a baseline.
    fresh = EVSScorer()
    short_bad = _alpha(640, amplitude=20.0)
    short_bad[300] = 250.0
    assert _baseline(fresh, short_bad) is None
    assert not fresh.has_baseline
    short_rep = fresh.last_baseline_report()
    assert short_rep is not None
    assert short_rep["evaluated_windows"] == 1
    assert short_rep["accepted_windows"] == 0
    assert short_rep["rejected_windows"] == 1
    assert short_rep["accepted"] is False
    assert short_rep["refusal_reason"] is not None

    fresh.reset()
    assert fresh.last_baseline_report() is None


def test_rest_and_websocket_routes_report_rejected_windows_and_refusals(
    app: FastAPI,
    grant_biometrics: Callable[[str], None],
) -> None:
    """REST /baseline/finalize, /baseline/stop, and /ws/evs surface baseline_report and refusals."""
    user_id = "evs-artefact-parity-user"
    token = create_token(user_id, _AUTH_SECRET)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}

    # REST: 5-window default baseline (6144 samples = 24 s) with one injected 300 uV blink.
    clean = _alpha(6144, amplitude=20.0)
    with_blink = _inject_blink(clean, start=5500, width=50, peak_uv=300.0)

    assert client.post("/api/v1/evs/reset", headers=headers).status_code == 200
    assert client.post("/api/v1/evs/baseline/start", headers=headers).status_code == 200
    denied = client.post(
        "/api/v1/evs/baseline/sample", headers=headers, json={"voltages": with_blink}
    )
    assert denied.status_code == 403
    assert denied.json()["detail"]["reason"] == "missing_grant"

    with client.websocket_connect(f"/ws/evs?token={token}") as pending:
        pending.send_json({"action": "configure", "sample_rate": 256.0})
        assert pending.receive_json()["type"] == "configured"
        pending.send_json({"action": "baseline_start"})
        assert pending.receive_json()["type"] == "baseline_started"
        pending.send_json({"action": "baseline_data", "voltages": with_blink})
        assert pending.receive_json() == {
            "type": "error",
            "code": "privacy_choice_required",
            "purpose": "PUR-BIOMETRIC",
            "reason": "missing_grant",
        }
        pending.send_json({"action": "baseline_finalize"})
        assert pending.receive_json() == {"type": "error", "msg": "not configured"}

    # Continue the same REST baseline. Only the accepted batch may count.
    grant_biometrics(user_id)
    assert (
        client.post(
            "/api/v1/evs/baseline/sample", headers=headers, json={"voltages": with_blink}
        ).status_code
        == 200
    )
    fin = client.post("/api/v1/evs/baseline/finalize", headers=headers).json()
    assert fin["baseline"] is not None
    assert fin["baseline_report"] == {
        "evaluated_windows": 5,
        "accepted_windows": 4,
        "rejected_windows": 1,
        "accepted": True,
        "refusal_reason": None,
    }

    # REST /baseline/stop: mostly artefactual baseline is refused with caller-safe reason.
    all_bad = _alpha(6144, amplitude=20.0)
    for pos in (500, 2000, 3500, 5000):
        all_bad[pos] = 300.0
    client.post("/api/v1/evs/reset", headers=headers)
    client.post("/api/v1/evs/baseline/start", headers=headers)
    client.post("/api/v1/evs/baseline/sample", headers=headers, json={"voltages": all_bad})
    stop = client.post("/api/v1/evs/baseline/stop", headers=headers).json()
    assert stop["status"] == "error"
    assert "too few clean windows" in stop["error"]
    assert stop["baseline_report"]["accepted"] is False
    assert stop["baseline_report"]["rejected_windows"] >= 4

    # WebSocket /ws/evs parity: blink accepted with rejection count; mostly bad refused.
    with client.websocket_connect(f"/ws/evs?token={token}") as ws:
        ws.send_json(
            {
                "action": "configure",
                "sample_rate": 256.0,
                "window_seconds": 1.0,
                "update_interval_ms": 100,
                "artifact_threshold_uv": 150.0,
                "target_hz": 10.0,
            }
        )
        assert ws.receive_json()["type"] == "configured"

        ws.send_json({"action": "baseline_start"})
        assert ws.receive_json()["type"] == "baseline_started"
        ws_blink = _inject_blink(_alpha(1280, amplitude=20.0), start=620, width=40, peak_uv=300.0)
        ws.send_json({"action": "baseline_data", "voltages": ws_blink})
        assert ws.receive_json()["type"] == "baseline_data_received"
        ws.send_json({"action": "baseline_finalize"})
        ws_fin = ws.receive_json()
        assert ws_fin["type"] == "baseline_finalized"
        assert ws_fin["baseline"] is not None
        assert ws_fin["baseline_report"]["accepted"] is True
        assert ws_fin["baseline_report"]["rejected_windows"] >= 1

        ws.send_json({"action": "baseline_start"})
        assert ws.receive_json()["type"] == "baseline_started"
        ws_bad = _alpha(768, amplitude=20.0)
        for pos in (300, 450, 600, 720):
            ws_bad[pos] = 250.0
        ws.send_json({"action": "baseline_data", "voltages": ws_bad})
        assert ws.receive_json()["type"] == "baseline_data_received"
        ws.send_json({"action": "baseline_finalize"})
        ws_refused = ws.receive_json()
        assert ws_refused["type"] == "baseline_finalized"
        assert ws_refused["baseline"] is None
        assert ws_refused["baseline_report"]["accepted"] is False
        assert "too few clean windows" in ws_refused["baseline_report"]["refusal_reason"]
