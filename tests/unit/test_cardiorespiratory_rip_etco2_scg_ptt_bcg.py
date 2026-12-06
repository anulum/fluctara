# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit Tests for Cardiorespiratory Sensorics
"""Real-surface unit tests for dual-band RIP, capnography, SCG R–AO/PAT/PTT, and local JSON BCG."""

from __future__ import annotations

import contextlib
import json
import math
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import numpy as np
import pytest

from fluctara.devices.cardiorespiratory import (
    BCG_DEVICE_PROFILES,
    CAPNOGRAPHY_DEVICE_PROFILES,
    HYPOCAPNIA_ETCO2_THRESHOLD_MMHG,
    MAX_LOCAL_BCG_RESPONSE_BYTES,
    MIN_SAFE_PACING_BPM,
    RIP_DEVICE_PROFILES,
    analyse_capnogram,
    analyse_dual_rip,
    evaluate_hypocapnia_guard,
    extract_pulse_arrival_time,
    extract_scg_ppg_pulse_transit_time,
    extract_scg_r_ao_interval,
    fetch_local_bcg_snapshot,
    parse_local_bcg_payload,
    validate_local_bcg_url,
)
from fluctara.devices.errors import LocalHardwareRuntimeRequiredError


def _synthetic_rip_pair(
    phase_deg: float, *, fs_hz: float = 20.0, duration_s: float = 32.0, breath_hz: float = 0.25
) -> tuple[list[float], list[float]]:
    n = int(round(fs_hz * duration_s))
    t = np.arange(n, dtype=np.float64) / fs_hz
    phase_rad = math.radians(phase_deg)
    thoracic = np.sin(2.0 * math.pi * breath_hz * t + phase_rad)
    abdominal = np.sin(2.0 * math.pi * breath_hz * t)
    return thoracic.tolist(), abdominal.tolist()


@pytest.mark.parametrize("target_deg", [0.0, 30.0, 90.0, 150.0, 180.0])
def test_dual_rip_phase_angle_within_two_degrees(target_deg: float) -> None:
    """Hilbert Konno–Mead estimator recovers thoracoabdominal phase shifts within ±2°."""
    thoracic, abdominal = _synthetic_rip_pair(target_deg)
    res = analyse_dual_rip(thoracic, abdominal, sampling_rate_hz=20.0)
    assert abs(res.phase_angle_deg - target_deg) <= 2.0
    assert res.thoracoabdominal_asynchrony_index == pytest.approx(res.phase_angle_deg / 180.0)
    assert len(res.weighted_rip_sum) == len(thoracic)
    if target_deg == 0.0:
        assert res.paradox_ratio < 0.05
        assert res.breathing_rate_bpm == pytest.approx(15.0, abs=0.5)
    elif target_deg == 180.0:
        assert res.paradox_ratio > 0.90


def test_dual_rip_unequal_weights_signed_phase_short_window_and_profiles() -> None:
    """Unequal Konno–Mead weights, negative phase, short windows, and honest profile status."""
    fs_hz = 20.0
    t = np.arange(int(32.0 * fs_hz), dtype=np.float64) / fs_hz
    thoracic = 3.0 * np.sin(2.0 * math.pi * 0.25 * t - math.radians(45.0)) + 1.5
    abdominal = 1.0 * np.sin(2.0 * math.pi * 0.25 * t) - 0.5
    w_rc = 0.8
    w_ab = 0.2
    neg = analyse_dual_rip(
        thoracic.tolist(),
        abdominal.tolist(),
        sampling_rate_hz=fs_hz,
        ribcage_weight=w_rc,
        abdomen_weight=w_ab,
    )
    assert neg.signed_phase_deg < 0.0
    assert abs(neg.signed_phase_deg + 45.0) <= 2.0
    expected_sum = w_rc * (thoracic - np.mean(thoracic)) + w_ab * (abdominal - np.mean(abdominal))
    np.testing.assert_allclose(neg.weighted_rip_sum, expected_sum, rtol=1e-9, atol=1e-9)

    # 12 samples at 20 Hz -> len < 20 (no edge trim) and lowest non-DC FFT bin is 1.67 Hz > 1.5 Hz
    t_short = np.arange(12, dtype=np.float64) / 20.0
    th_s = np.sin(2.0 * math.pi * 2.5 * t_short).tolist()
    ab_s = np.cos(2.0 * math.pi * 2.5 * t_short).tolist()
    short_res = analyse_dual_rip(th_s, ab_s, sampling_rate_hz=20.0)
    assert short_res.breathing_rate_bpm == 0.0
    assert 0.0 <= short_res.phase_angle_deg <= 180.0

    assert len(RIP_DEVICE_PROFILES) == 4
    assert all(p.qualification_status == "NOT_INTEGRATED" for p in RIP_DEVICE_PROFILES)


def test_dual_rip_validation_refusals() -> None:
    """Malformed dual-band RIP inputs raise ValueError."""
    th, ab = _synthetic_rip_pair(15.0, duration_s=2.0)
    with pytest.raises(ValueError, match="equal length >= 8"):
        analyse_dual_rip(th[:7], ab[:7], sampling_rate_hz=20.0)
    with pytest.raises(ValueError, match="equal length >= 8"):
        analyse_dual_rip(th, ab[:-1], sampling_rate_hz=20.0)
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        analyse_dual_rip(th, ab, sampling_rate_hz=0.0)
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        analyse_dual_rip(th, ab, sampling_rate_hz=math.nan)
    with pytest.raises(ValueError, match="ribcage_weight"):
        analyse_dual_rip(th, ab, sampling_rate_hz=20.0, ribcage_weight=0.0)
    with pytest.raises(ValueError, match="ribcage_weight"):
        analyse_dual_rip(th, ab, sampling_rate_hz=20.0, abdomen_weight=math.inf)
    bad = list(th)
    bad[3] = math.nan
    with pytest.raises(ValueError, match="finite"):
        analyse_dual_rip(bad, ab, sampling_rate_hz=20.0)
    with pytest.raises(ValueError, match="non-zero variance"):
        analyse_dual_rip([1.0] * 16, ab[:16], sampling_rate_hz=20.0)
    with pytest.raises(ValueError, match="non-zero variance"):
        analyse_dual_rip(th[:16], [2.0] * 16, sampling_rate_hz=20.0)


def test_capnogram_extraction_and_hypocapnia_guard() -> None:
    """Capnogram extraction, advisory < 30 mmHg cadence ceiling, and honest profile status."""
    fs_hz = 20.0
    t = np.arange(int(30.0 * fs_hz), dtype=np.float64) / fs_hz
    co2 = 0.5 + 37.5 * np.maximum(0.0, np.sin(2.0 * math.pi * 0.2 * t))
    summary = analyse_capnogram(co2.tolist(), sampling_rate_hz=fs_hz)
    assert summary.breath_count >= 5
    assert summary.etco2_mmhg == pytest.approx(38.0, abs=0.5)
    assert summary.min_co2_mmhg == pytest.approx(0.5, abs=0.1)
    assert summary.respiratory_rate_bpm == pytest.approx(12.0, abs=0.4)

    single = [0.0, 0.0, 5.0, 20.0, 35.0, 20.0, 5.0, 0.0, 0.0, 0.0]
    one_summary = analyse_capnogram(single, sampling_rate_hz=2.0)
    assert one_summary.breath_count == 1
    assert one_summary.etco2_mmhg == pytest.approx(35.0)
    assert one_summary.respiratory_rate_bpm == 0.0

    flat = analyse_capnogram([36.0] * 16, sampling_rate_hz=20.0)
    assert flat.breath_count == 0
    assert flat.etco2_mmhg == pytest.approx(36.0)
    assert flat.respiratory_rate_bpm == 0.0

    high_req = evaluate_hypocapnia_guard(27.5, 12.0)
    assert high_req.guard_triggered is True
    assert high_req.pacing_slowdown_required is True
    assert high_req.effective_bpm == pytest.approx(6.0)
    assert "advisory" in high_req.reason
    assert "to prevent hypocapnia" not in high_req.reason

    mid_req = evaluate_hypocapnia_guard(28.0, 7.0)
    assert mid_req.guard_triggered is True
    assert mid_req.effective_bpm == pytest.approx(5.25)

    slow_req = evaluate_hypocapnia_guard(28.0, 3.5)
    assert slow_req.guard_triggered is True
    assert slow_req.effective_bpm == pytest.approx(3.5)

    boundary = evaluate_hypocapnia_guard(HYPOCAPNIA_ETCO2_THRESHOLD_MMHG, 10.0)
    assert boundary.guard_triggered is False
    assert boundary.pacing_slowdown_required is False
    assert boundary.effective_bpm == pytest.approx(10.0)

    assert len(CAPNOGRAPHY_DEVICE_PROFILES) == 3
    assert all(p.qualification_status == "NOT_INTEGRATED" for p in CAPNOGRAPHY_DEVICE_PROFILES)


def test_capnography_validation_refusals() -> None:
    """Invalid capnogram waveforms and guard parameters raise ValueError."""
    with pytest.raises(ValueError, match="at least 8"):
        analyse_capnogram([10.0] * 7, sampling_rate_hz=20.0)
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        analyse_capnogram([10.0] * 10, sampling_rate_hz=-5.0)
    with pytest.raises(ValueError, match="within \\[0.0, 120.0\\]"):
        analyse_capnogram([-1.0] + [20.0] * 9, sampling_rate_hz=20.0)
    with pytest.raises(ValueError, match="within \\[0.0, 120.0\\]"):
        analyse_capnogram([125.0] + [20.0] * 9, sampling_rate_hz=20.0)
    with pytest.raises(ValueError, match="within \\[0.0, 120.0\\]"):
        analyse_capnogram([math.nan] + [20.0] * 9, sampling_rate_hz=20.0)

    with pytest.raises(ValueError, match="etco2_mmhg"):
        evaluate_hypocapnia_guard(-0.1, 6.0)
    with pytest.raises(ValueError, match="etco2_mmhg"):
        evaluate_hypocapnia_guard(121.0, 6.0)
    with pytest.raises(ValueError, match="requested_bpm"):
        evaluate_hypocapnia_guard(35.0, 0.0)
    with pytest.raises(ValueError, match="threshold_mmhg"):
        evaluate_hypocapnia_guard(35.0, 6.0, threshold_mmhg=0.0)
    with pytest.raises(ValueError, match="slowdown_cap_bpm"):
        evaluate_hypocapnia_guard(35.0, 6.0, slowdown_cap_bpm=MIN_SAFE_PACING_BPM - 0.5)
    with pytest.raises(ValueError, match="slowdown_factor"):
        evaluate_hypocapnia_guard(35.0, 6.0, slowdown_factor=1.0)


def test_scg_r_ao_pat_and_true_vascular_ptt_exact_separation() -> None:
    """R-to-AO (60 ms), PAT (250 ms), and true vascular PTT (190 ms) separate cleanly."""
    # Exact analytical beat vector: AO = R + 60 ms, PPG foot = R + 250 ms -> PTT = 190.0 ms
    fs_hi = 1000.0
    n_hi = int(3.0 * fs_hi)
    t_hi = np.arange(n_hi, dtype=np.float64) / fs_hi
    r_exact = [0.5, 1.5]
    scg_exact = np.zeros(n_hi, dtype=np.float64)
    ppg_exact = np.zeros(n_hi, dtype=np.float64)
    for t_r in r_exact:
        scg_exact += 0.5 * np.exp(-0.5 * ((t_hi - (t_r + 0.060)) / 0.005) ** 2)
        rise = np.clip((t_hi - (t_r + 0.250)) / 0.080, 0.0, 1.0)
        decay = np.exp(-np.maximum(0.0, t_hi - (t_r + 0.330)) / 0.120)
        ppg_exact += np.where(t_hi >= t_r + 0.250, rise * decay, 0.0)

    r_ao_exact = extract_scg_r_ao_interval(r_exact, scg_exact.tolist(), sampling_rate_hz=fs_hi)
    pat_exact = extract_pulse_arrival_time(r_exact, ppg_exact.tolist(), sampling_rate_hz=fs_hi)
    ptt_exact = extract_scg_ppg_pulse_transit_time(
        r_exact, scg_exact.tolist(), ppg_exact.tolist(), sampling_rate_hz=fs_hi
    )
    assert r_ao_exact.median_r_ao_ms == pytest.approx(60.0, abs=0.5)
    assert pat_exact.median_pat_ms == pytest.approx(250.0, abs=1.0)
    assert ptt_exact.median_ptt_ms == pytest.approx(190.0, abs=1.0)
    assert ptt_exact.paired_beats == 2
    assert ptt_exact.rejected_beats == 0

    # Mixed valid and rejected beats across SCG, PPG, and joint PTT pairing
    fs_hz = 200.0
    n = int(6.0 * fs_hz)
    t = np.arange(n, dtype=np.float64) / fs_hz
    r_peaks = [0.5, 1.5, 2.5, 3.5, 4.5, 5.8]
    scg = np.zeros(n, dtype=np.float64)
    ppg = np.zeros(n, dtype=np.float64)
    # 3 valid joint beats: AO at +60/+65/+70 ms, PPG foot at +240/+250/+260 ms -> PTT 180/185/190
    for t_r, ao_s, foot_s in zip(
        (0.5, 1.5, 2.5), (0.060, 0.065, 0.070), (0.240, 0.250, 0.260), strict=True
    ):
        scg += 0.4 * np.exp(-0.5 * ((t - (t_r + ao_s)) / 0.008) ** 2)
        rise = np.clip((t - (t_r + foot_s)) / 0.08, 0.0, 1.0)
        decay = np.exp(-np.maximum(0.0, t - (t_r + foot_s + 0.08)) / 0.12)
        ppg += np.where(t >= t_r + foot_s, rise * decay, 0.0)
    # Beat at 3.5 s: valid AO (+180 ms) + PPG foot (+185 ms) -> PTT = 5 ms < MIN_PTT_MS (rejected)
    scg += 0.4 * np.exp(-0.5 * ((t - 3.680) / 0.008) ** 2)
    rise_35 = np.clip((t - 3.685) / 0.08, 0.0, 1.0)
    decay_35 = np.exp(-np.maximum(0.0, t - 3.765) / 0.12)
    ppg += np.where(t >= 3.685, rise_35 * decay_35, 0.0)
    # Beat at 4.5 s: flat SCG + early PPG artifact (< 50 ms PAT -> rejected)
    early_mask = (t >= 4.515) & (t <= 4.535)
    ppg[early_mask] = np.linspace(0.0, 2.0, int(np.sum(early_mask)))
    # Beat at 5.8 s: truncated tail

    r_ao = extract_scg_r_ao_interval(r_peaks, scg.tolist(), sampling_rate_hz=fs_hz)
    assert r_ao.paired_beats == 4
    assert r_ao.rejected_beats == 2

    pat = extract_pulse_arrival_time(r_peaks, ppg.tolist(), sampling_rate_hz=fs_hz)
    assert pat.paired_beats == 4
    assert pat.rejected_beats == 2

    ptt = extract_scg_ppg_pulse_transit_time(
        r_peaks, scg.tolist(), ppg.tolist(), sampling_rate_hz=fs_hz
    )
    assert ptt.paired_beats == 3
    assert ptt.rejected_beats == 3
    assert ptt.median_ptt_ms == pytest.approx(185.0, abs=6.0)

    # All-rejected refusals
    with pytest.raises(ValueError, match="No valid sternal SCG AO peak"):
        extract_scg_r_ao_interval([0.5], [0.0] * 100, sampling_rate_hz=fs_hz)
    with pytest.raises(ValueError, match="No valid PPG systolic foot"):
        extract_pulse_arrival_time([0.5], [1.0] * 250, sampling_rate_hz=fs_hz)
    with pytest.raises(ValueError, match="No beat yielded both"):
        extract_scg_ppg_pulse_transit_time([0.5], [0.0] * 250, [1.0] * 250, sampling_rate_hz=fs_hz)


def test_scg_ptt_validation_refusals() -> None:
    """Malformed R-peaks or waveforms raise ValueError."""
    wf = [0.0, 0.1, 0.2, 0.3, 0.4]
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        extract_scg_r_ao_interval([0.1], wf, sampling_rate_hz=0.0)
    with pytest.raises(ValueError, match="At least one"):
        extract_scg_r_ao_interval([], wf, sampling_rate_hz=100.0)
    with pytest.raises(ValueError, match="strictly increasing"):
        extract_scg_r_ao_interval([0.5, 0.5], wf, sampling_rate_hz=100.0)
    with pytest.raises(ValueError, match="strictly increasing"):
        extract_scg_r_ao_interval([-0.1], wf, sampling_rate_hz=100.0)
    with pytest.raises(ValueError, match="at least 4"):
        extract_pulse_arrival_time([0.1], [0.0, 0.1, 0.2], sampling_rate_hz=100.0)
    with pytest.raises(ValueError, match="finite"):
        extract_pulse_arrival_time([0.1], [0.0, math.nan, 0.2, 0.3], sampling_rate_hz=100.0)
    with pytest.raises(ValueError, match="equal length"):
        extract_scg_ppg_pulse_transit_time([0.1], wf, wf + [0.5], sampling_rate_hz=100.0)


def test_local_bcg_payload_url_and_honest_profiles() -> None:
    """Generic local-LAN JSON BCG parser, URL SSRF guard, and honest Emfit NOT_INTEGRATED status."""
    profiles = {p.profile_id: p for p in BCG_DEVICE_PROFILES}
    assert profiles["local_lan_json_bcg"].qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    assert profiles["emfit_qs_bcg"].qualification_status == "NOT_INTEGRATED"
    assert profiles["emfit_qs_bcg"].transport == "cloud_oauth"

    base: dict[str, Any] = {
        "timestamp_s": 1700000000.5,
        "heart_rate_bpm": 58.0,
        "respiratory_rate_bpm": 12.5,
        "actigraphy_au": 1.2,
        "signal_quality": 0.92,
        "bed_occupied": True,
        "bcg_samples": [0.01, -0.02, 0.05],
    }
    frame = parse_local_bcg_payload(base)
    assert frame.heart_rate_bpm == pytest.approx(58.0)
    assert frame.bcg_samples == (0.01, -0.02, 0.05)

    unoccupied = parse_local_bcg_payload({**base, "bed_occupied": False, "bcg_samples": ()})
    assert unoccupied.bed_occupied is False
    assert unoccupied.bcg_samples == ()

    bad_payloads: list[dict[str, Any]] = [
        {k: v for k, v in base.items() if k != "heart_rate_bpm"},
        {**base, "heart_rate_bpm": True},
        {**base, "heart_rate_bpm": "58"},
        {**base, "heart_rate_bpm": math.nan},
        {**base, "timestamp_s": -1.0},
        {**base, "heart_rate_bpm": 261.0},
        {**base, "respiratory_rate_bpm": 91.0},
        {**base, "actigraphy_au": -0.5},
        {**base, "signal_quality": 1.1},
        {**base, "bed_occupied": "yes"},
        {**base, "bcg_samples": "not-a-list"},
        {**base, "bcg_samples": [True]},
        {**base, "bcg_samples": [math.inf]},
    ]
    for bad in bad_payloads:
        with pytest.raises(ValueError):
            parse_local_bcg_payload(bad)

    assert validate_local_bcg_url("http://localhost:8080/bcg") == "http://localhost:8080/bcg"
    assert (
        validate_local_bcg_url("http://127.0.0.1:9000/v1/bcg?format=json")
        == "http://127.0.0.1:9000/v1/bcg?format=json"
    )
    assert validate_local_bcg_url("https://192.168.1.50/bcg") == "https://192.168.1.50/bcg"
    assert validate_local_bcg_url("http://[::1]:8080/bcg") == "http://[::1]:8080/bcg"

    for bad_url in (
        "ftp://127.0.0.1/bcg",
        "http:///no-host",
        "http://example.com/bcg",
        "http://8.8.8.8/bcg",
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0/bcg",
        "http://127.0.0.1:99999/bcg",
    ):
        with pytest.raises(ValueError):
            validate_local_bcg_url(bad_url)


def test_local_bcg_http_fetch_and_production_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real loopback HTTP server exercises generic JSON BCG polling, size caps, and VPS refusal."""
    valid_bytes = json.dumps(
        {
            "timestamp_s": 100.0,
            "heart_rate_bpm": 62.0,
            "respiratory_rate_bpm": 13.0,
            "actigraphy_au": 0.4,
            "signal_quality": 0.95,
            "bed_occupied": True,
            "bcg_samples": [0.1, 0.2],
        }
    ).encode("utf-8")

    class _LocalBcgHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                if self.path in {"/ok", "/ok?format=json"}:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(valid_bytes)
                elif self.path == "/status500":
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b"error")
                elif self.path == "/oversize":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"x" * (MAX_LOCAL_BCG_RESPONSE_BYTES + 16))
                elif self.path == "/dvmstatus.htm":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"hr=62<br>\r\nrr=13<br>\r\nact=4<br>\r\n")
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"[1, 2, 3]")

        def log_message(self, format: str, *args: Any) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalBcgHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)

        frame = fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/ok")
        assert frame.heart_rate_bpm == pytest.approx(62.0)
        assert frame.bcg_samples == (0.1, 0.2)

        frame_q = fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/ok?format=json")
        assert frame_q.signal_quality == pytest.approx(0.95)

        with pytest.raises(ValueError, match="HTTP 500"):
            fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/status500")
        with pytest.raises(ValueError, match="1 MiB"):
            fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/oversize")
        with pytest.raises(ValueError, match="valid UTF-8 JSON"):
            fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/dvmstatus.htm")
        with pytest.raises(ValueError, match="must be an object"):
            fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/listjson")
        with pytest.raises(ValueError, match="timeout_s"):
            fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/ok", timeout_s=0.0)

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            unused_port = sock.getsockname()[1]
        with pytest.raises(ValueError, match="Failed to read local BCG endpoint"):
            fetch_local_bcg_snapshot(f"http://127.0.0.1:{unused_port}/ok", timeout_s=0.5)
        with pytest.raises(ValueError, match="Failed to read local BCG endpoint"):
            fetch_local_bcg_snapshot(f"https://127.0.0.1:{unused_port}/ok", timeout_s=0.5)

        monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            fetch_local_bcg_snapshot(f"http://127.0.0.1:{port}/ok")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)
