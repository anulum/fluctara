# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Live pylsl integration and REST route tests for LSL research profiles
"""Real in-process pylsl outlet acquisition and FastAPI route tests for LSL profiles."""

from __future__ import annotations

import math
import threading
import time
from uuid import uuid4

import pylsl
import pytest
from fastapi.testclient import TestClient

from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.neuro.lsl_profiles import (
    LSL_RESEARCH_PROFILES,
    MIN_CLOCK_UNCERTAINTY_NS,
    acquire_lsl_profile_window,
)
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _make_outlet(
    *,
    name: str,
    stream_type: str,
    manufacturer: str,
    montage: str,
    channels: list[tuple[str, str, str]],
    source_id: str,
    channel_count_override: int | None = None,
) -> pylsl.StreamOutlet:
    """Create a real in-process pylsl.StreamOutlet carrying structured <desc> XML."""
    ch_count = channel_count_override if channel_count_override is not None else len(channels)
    info = pylsl.StreamInfo(
        name=name,
        type=stream_type,
        channel_count=ch_count,
        nominal_srate=100.0,
        channel_format=pylsl.cf_float32,
        source_id=source_id,
    )
    desc = info.desc()
    desc.append_child_value("manufacturer", manufacturer)
    desc.append_child("cap").append_child_value("labelscheme", montage)
    chs = desc.append_child("channels")
    for label, unit, ch_type in channels:
        ch = chs.append_child("channel")
        ch.append_child_value("label", label)
        ch.append_child_value("unit", unit)
        ch.append_child_value("type", ch_type)
        loc = ch.append_child("location")
        loc.append_child_value("X", "0.01")
        loc.append_child_value("Y", "0.02")
        loc.append_child_value("Z", "0.03")
        loc.append_child_value("unit", "m")
    return pylsl.StreamOutlet(info)


def test_acquire_lsl_profile_window_live_outlet_scaling_and_clock_sync() -> None:
    """Live pylsl.StreamOutlet scales mV -> uV and degF -> Cel with time_correction() applied."""
    source_id = f"fluctara-liveamp-{uuid4().hex[:10]}"
    outlet = _make_outlet(
        name="LiveAmp-Test",
        stream_type="EEG",
        manufacturer="Brain Products",
        montage="10-20",
        channels=[("Cz", "mV", "EEG"), ("SkinTemp", "degF", "Temp")],
        source_id=source_id,
    )
    stop = threading.Event()

    def _pusher() -> None:
        while not stop.is_set():
            outlet.push_sample([0.05, 98.6])
            time.sleep(0.01)

    thread = threading.Thread(target=_pusher, daemon=True)
    thread.start()
    try:
        window = acquire_lsl_profile_window(source_id, sample_count=4, timeout_s=60.0)
    finally:
        stop.set()
        thread.join(timeout=120)

    assert window.stream.matched_profile_id == "brain_products_liveamp"
    assert window.clock_uncertainty_ns == MIN_CLOCK_UNCERTAINTY_NS
    assert math.isfinite(window.clock_offset_s)
    assert len(window.corrected_timestamps_s) == 4
    assert len(window.scaled_samples) == 4
    for ch0_uv, ch1_cel in window.scaled_samples:
        assert ch0_uv == pytest.approx(50.0, abs=1e-2)
        assert ch1_cel == pytest.approx(37.0, abs=1e-2)


def test_acquire_lsl_profile_window_guards_timeouts_and_corrupt_samples(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hosted refusal, argument checks, missing/silent outlets, and bad samples fail closed."""
    monkeypatch.setenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", "0")
    with pytest.raises(LocalHardwareRuntimeRequiredError):
        acquire_lsl_profile_window("any-source")
    monkeypatch.delenv("FLUCTARA_LOCAL_HARDWARE_ENABLED", raising=False)

    with pytest.raises(ValueError, match="source_id"):
        acquire_lsl_profile_window("   ")
    with pytest.raises(ValueError, match="sample_count"):
        acquire_lsl_profile_window("src", sample_count=0)
    with pytest.raises(ValueError, match="timeout_s"):
        acquire_lsl_profile_window("src", timeout_s=0.0)

    # Non-existent stream times out
    with pytest.raises(TimeoutError, match="No LSL stream resolved"):
        acquire_lsl_profile_window(f"absent-{uuid4().hex[:8]}", timeout_s=0.15)

    # Silent stream (exists but never pushes samples) times out on pull
    silent_id = f"fluctara-silent-{uuid4().hex[:10]}"
    _silent_outlet = _make_outlet(
        name="BioSemi-Silent",
        stream_type="EEG",
        manufacturer="BioSemi",
        montage="ABC-radial",
        channels=[("A1", "uV", "EEG")],
        source_id=silent_id,
    )
    with pytest.raises(TimeoutError, match="Timed out pulling sample"):
        acquire_lsl_profile_window(silent_id, sample_count=1, timeout_s=1.0)

    # Channel-count mismatch between numeric stream and XML descriptor
    mismatch_id = f"fluctara-mismatch-{uuid4().hex[:10]}"
    mismatch_outlet = _make_outlet(
        name="BIOPAC-Mismatch",
        stream_type="EXG",
        manufacturer="BIOPAC",
        montage="multimodal-exg",
        channels=[("Ch1", "uV", "EXG")],
        source_id=mismatch_id,
        channel_count_override=2,
    )
    stop_m = threading.Event()

    def _push_mismatch() -> None:
        while not stop_m.is_set():
            mismatch_outlet.push_sample([1.0, 2.0])
            time.sleep(0.01)

    t_m = threading.Thread(target=_push_mismatch, daemon=True)
    t_m.start()
    try:
        with pytest.raises(ValueError, match="XML channel count"):
            acquire_lsl_profile_window(mismatch_id, sample_count=1, timeout_s=60.0)
    finally:
        stop_m.set()
        t_m.join(timeout=120)

    # Non-finite sample value refused fail closed
    nan_id = f"fluctara-nan-{uuid4().hex[:10]}"
    nan_outlet = _make_outlet(
        name="BioSemi-NaN",
        stream_type="EEG",
        manufacturer="BioSemi",
        montage="ABC-radial",
        channels=[("A1", "uV", "EEG")],
        source_id=nan_id,
    )
    stop_n = threading.Event()

    def _push_nan() -> None:
        while not stop_n.is_set():
            nan_outlet.push_sample([float("nan")])
            time.sleep(0.01)

    t_n = threading.Thread(target=_push_nan, daemon=True)
    t_n.start()
    try:
        with pytest.raises(ValueError, match="Non-finite LSL sample"):
            acquire_lsl_profile_window(nan_id, sample_count=1, timeout_s=60.0)
    finally:
        stop_n.set()
        t_n.join(timeout=120)


def test_lsl_profiles_rest_routes_auth_automap_and_refusals() -> None:
    """REST routes require auth, return 15 profiles, auto-map valid XML, and refuse hostile XML."""
    app = create_app()
    client = TestClient(app)
    token = create_token("lsl-research-user", _AUTH_SECRET)
    headers = {"Authorization": f"Bearer {token}"}

    # Anonymous access refused
    assert client.get("/api/v1/self-tracking-studies/lsl-profiles").status_code == 401
    assert (
        client.post(
            "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
            json={"xml_desc": "<desc/>"},
        ).status_code
        == 401
    )

    # Authenticated profile catalogue
    resp_list = client.get("/api/v1/self-tracking-studies/lsl-profiles", headers=headers)
    assert resp_list.status_code == 200
    profiles = resp_list.json()["profiles"]
    assert len(profiles) == len(LSL_RESEARCH_PROFILES) == 15
    assert all(p["qualification_status"] == "ADAPTER_IMPLEMENTED_UNQUALIFIED" for p in profiles)

    # Authenticated XML auto-mapping (Brain Products cEEGrid)
    xml_doc = (
        "<info>"
        "<name>cEEGrid-Left</name>"
        "<type>EEG</type>"
        "<nominal_srate>500</nominal_srate>"
        "<desc>"
        "<manufacturer>Brain Products</manufacturer>"
        "<cap><labelscheme>around-ear</labelscheme></cap>"
        "<channels><channel>"
        "<label>L1</label><unit>mV</unit><type>EEG</type>"
        "<location><X>-0.065</X><Y>-0.012</Y><Z>0.018</Z><unit>m</unit></location>"
        "</channel></channels>"
        "</desc></info>"
    )
    resp_map = client.post(
        "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
        headers=headers,
        json={"xml_desc": xml_doc},
    )
    assert resp_map.status_code == 200
    body = resp_map.json()
    assert body["matched_profile_id"] == "brain_products_ceegrid"
    assert body["channels"][0]["ucum_unit"] == "uV"
    assert body["channels"][0]["scale_to_ucum"] == pytest.approx(1000.0)
    assert body["channels"][0]["location_mm"] == pytest.approx([-65.0, -12.0, 18.0])

    overflow = client.post(
        "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
        headers=headers,
        json={"xml_desc": xml_doc.replace("<X>-0.065</X>", "<X>1e308</X>")},
    )
    assert overflow.status_code == 422
    assert (
        overflow.json()["detail"]
        == "LSL channel <location> coordinates must be finite in millimetres"
    )

    # Hostile DTD XML rejected with 422
    resp_dtd = client.post(
        "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
        headers=headers,
        json={"xml_desc": "<!DOCTYPE x><desc/>"},
    )
    assert resp_dtd.status_code == 422

    # Miscased UCUM unit (MV) and channel-type / unit dimension mismatch (uS on EEG) rejected 422
    resp_mv = client.post(
        "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
        headers=headers,
        json={
            "xml_desc": (
                "<desc><channels><channel>"
                "<label>Cz</label><unit>MV</unit><type>EEG</type>"
                "</channel></channels></desc>"
            )
        },
    )
    assert resp_mv.status_code == 422

    resp_dim = client.post(
        "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
        headers=headers,
        json={
            "xml_desc": (
                "<desc><channels><channel>"
                "<label>Cz</label><unit>uS</unit><type>EEG</type>"
                "</channel></channels></desc>"
            )
        },
    )
    assert resp_dim.status_code == 422

    # Centimetre location coordinates scale x10; unsupported/miscased location units rejected 422
    resp_cm = client.post(
        "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
        headers=headers,
        json={
            "xml_desc": (
                "<desc><channels><channel>"
                "<label>Fp1</label><unit>uV</unit><type>EEG</type>"
                "<location><X>-2.9</X><Y>8.4</Y><Z>-0.8</Z><unit>cm</unit></location>"
                "</channel></channels></desc>"
            )
        },
    )
    assert resp_cm.status_code == 200
    assert resp_cm.json()["channels"][0]["location_mm"] == pytest.approx([-29.0, 84.0, -8.0])

    for bad_loc_unit in ("in", "M"):
        resp_bad_loc = client.post(
            "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
            headers=headers,
            json={
                "xml_desc": (
                    "<desc><channels><channel>"
                    "<label>Fp1</label><unit>uV</unit><type>EEG</type>"
                    f"<location><X>-2.9</X><Y>8.4</Y><Z>-0.8</Z><unit>{bad_loc_unit}</unit>"
                    "</location></channel></channels></desc>"
                )
            },
        )
        assert resp_bad_loc.status_code == 422

    # Extra forbidden field rejected with 422
    resp_extra = client.post(
        "/api/v1/self-tracking-studies/lsl-profiles/auto-map",
        headers=headers,
        json={"xml_desc": xml_doc, "unexpected": 1},
    )
    assert resp_extra.status_code == 422
