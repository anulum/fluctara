# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep audio slice rendering, envelope, CORS, and continuity tests

"""Verify sleep audio synthesis, slice continuity, peak envelopes, CORS, and cue schedules."""

from __future__ import annotations

import io
import math
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.api.v1.deps import get_current_user_id
from fluctara.audio.quality import decode_wav
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.sleep.sleep_audio import (
    SleepStage as AudioSleepStage,
)
from fluctara.sleep.sleep_audio import (
    render_sleep_audio_slice,
)
from fluctara.sleep.tmr import (
    SLEEP_AUDIO_RENDER_PATH,
    TMR_EVIDENCE_CLASS,
)
from tests.integration._sleep_audio_helpers import (
    _sleep_client,
)


def test_sleep_audio_routes_render_all_modes_and_eight_hour_slices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every sleep_audio session type renders valid stereo WAVs up to an 8-hour offset."""
    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder={"user_id": "u1"})
    try:
        cases: list[dict[str, Any]] = [
            {
                "session_type": "sleep_induction",
                "duration_seconds": 28_800.0,
                "offset_seconds": 28_798.0,
                "chunk_seconds": 2.0,
                "start_stage": "wake",
                "end_stage": "n3",
                "sample_rate": 8000,
            },
            {
                "session_type": "rem_enhancement",
                "duration_seconds": 3600.0,
                "offset_seconds": 120.0,
                "chunk_seconds": 1.0,
                "sample_rate": 8000,
            },
            {
                "session_type": "wbtb",
                "duration_seconds": 1800.0,
                "offset_seconds": 890.0,
                "chunk_seconds": 1.0,
                "delivery": "binaural",
                "sample_rate": 8000,
            },
            {
                "session_type": "wbtb",
                "duration_seconds": 1800.0,
                "offset_seconds": 0.0,
                "chunk_seconds": 1.0,
                "delivery": "amplitude_modulation",
                "sample_rate": 8000,
            },
            {
                "session_type": "power_nap",
                "duration_seconds": 1200.0,
                "offset_seconds": 400.0,
                "chunk_seconds": 1.0,
                "sample_rate": 8000,
            },
            {
                "session_type": "core_sleep",
                "duration_seconds": 28_800.0,
                "offset_seconds": 14_400.0,
                "chunk_seconds": 1.0,
                "sample_rate": 8000,
            },
            {
                "session_type": "reality_check",
                "duration_seconds": 7200.0,
                "offset_seconds": 0.0,
                "chunk_seconds": 1.0,
                "interval_minutes": 10.0,
                "sample_rate": 8000,
            },
        ]
        for payload in cases:
            resp = client.post(SLEEP_AUDIO_RENDER_PATH, json=payload)
            assert resp.status_code == 200, resp.text
            assert resp.headers["content-type"].startswith("audio/wav")
            assert resp.headers["x-fluctara-sleep-evidence-class"] == TMR_EVIDENCE_CLASS
            audio, fmt = decode_wav(resp.content)
            expected_frames = int(round(payload["chunk_seconds"] * payload["sample_rate"]))
            assert audio.shape[0] == expected_frames
            assert fmt["sample_rate"] == payload["sample_rate"]
            assert np.all(np.isfinite(audio))
            assert float(np.max(np.abs(audio))) <= 0.35

        # Direct slice helper rejects invalid bounds and unsupported session_type.
        with pytest.raises(ValueError, match="duration_seconds"):
            render_sleep_audio_slice(
                session_type="core_sleep", duration_seconds=0.5, sample_rate=8000
            )
        with pytest.raises(ValueError, match="offset_seconds"):
            render_sleep_audio_slice(
                session_type="core_sleep",
                duration_seconds=10.0,
                offset_seconds=10.0,
                sample_rate=8000,
            )
        with pytest.raises(ValueError, match="chunk_seconds"):
            render_sleep_audio_slice(
                session_type="core_sleep",
                duration_seconds=10.0,
                chunk_seconds=90.0,
                sample_rate=8000,
            )
        with pytest.raises(ValueError, match="interval_minutes"):
            render_sleep_audio_slice(
                session_type="reality_check",
                duration_seconds=60.0,
                chunk_seconds=1.0,
                interval_minutes=0.0,
                sample_rate=8000,
            )
        with pytest.raises(ValueError, match="Unsupported sleep audio"):
            render_sleep_audio_slice(
                session_type="unknown_mode",
                duration_seconds=60.0,
                chunk_seconds=1.0,
                sample_rate=8000,
            )
        # Default chunk_seconds=None clamps to remaining duration cleanly.
        short_stream = render_sleep_audio_slice(
            session_type="sleep_induction",
            duration_seconds=2.0,
            offset_seconds=0.0,
            chunk_seconds=None,
            start_stage=AudioSleepStage.WAKE,
            end_stage=AudioSleepStage.N2,
            sample_rate=8000,
        )
        assert short_stream.frame_count == 16_000
        # HTTP route refuses offset >= duration_seconds with 422.
        bad_offset = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={"session_type": "core_sleep", "duration_seconds": 10.0, "offset_seconds": 10.0},
        )
        assert bad_offset.status_code == 422
    finally:
        engine.dispose()


def test_sleep_audio_slices_match_full_render_envelope_and_truthful_peak_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every slice matches full-render loudness without boundary dips and reports true peak dBFS."""
    import io
    import math
    import wave

    from fluctara.audio.pcm_stream import PcmWavStream
    from fluctara.sleep.sleep_audio import (
        SleepStage,
        render_core_sleep,
        render_power_nap,
        render_reality_check,
        render_rem_enhancement,
        render_sleep_audio_slice,
        render_sleep_induction,
        render_wake_back_to_bed,
    )

    def _decode_stream(stream: PcmWavStream) -> np.ndarray:
        raw = b"".join(stream.iter_bytes())
        with wave.open(io.BytesIO(raw), "rb") as wf:
            ch = wf.getnchannels()
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float64)
            return (pcm / 32768.0).reshape(-1, ch)

    sr = 8000
    comparisons = [
        (
            "sleep_induction_early",
            render_sleep_induction(
                duration_minutes=2.0,
                start_stage=SleepStage.WAKE,
                end_stage=SleepStage.N3,
                sample_rate=sr,
            ),
            render_sleep_audio_slice(
                session_type="sleep_induction",
                duration_seconds=120.0,
                offset_seconds=10.0,
                chunk_seconds=20.0,
                start_stage=SleepStage.WAKE,
                end_stage=SleepStage.N3,
                sample_rate=sr,
            ),
            10.0,
            1.2,
        ),
        (
            "sleep_induction_late",
            render_sleep_induction(
                duration_minutes=2.0,
                start_stage=SleepStage.WAKE,
                end_stage=SleepStage.N3,
                sample_rate=sr,
            ),
            render_sleep_audio_slice(
                session_type="sleep_induction",
                duration_seconds=120.0,
                offset_seconds=90.0,
                chunk_seconds=20.0,
                start_stage=SleepStage.WAKE,
                end_stage=SleepStage.N3,
                sample_rate=sr,
            ),
            90.0,
            1.2,
        ),
        (
            "sleep_induction_pink_n1_rem",
            render_sleep_induction(
                duration_minutes=2.0,
                start_stage=SleepStage.N1,
                end_stage=SleepStage.REM,
                sample_rate=sr,
            ),
            render_sleep_audio_slice(
                session_type="sleep_induction",
                duration_seconds=120.0,
                offset_seconds=40.0,
                chunk_seconds=20.0,
                start_stage=SleepStage.N1,
                end_stage=SleepStage.REM,
                sample_rate=sr,
            ),
            40.0,
            1.2,
        ),
        (
            "rem_enhancement",
            render_rem_enhancement(duration_minutes=2.0, sample_rate=sr),
            render_sleep_audio_slice(
                session_type="rem_enhancement",
                duration_seconds=120.0,
                offset_seconds=30.0,
                chunk_seconds=20.0,
                sample_rate=sr,
            ),
            30.0,
            0.1,
        ),
        (
            "wbtb_binaural",
            render_wake_back_to_bed(
                wake_minutes=1, return_minutes=1, delivery="binaural", sample_rate=sr
            ),
            render_sleep_audio_slice(
                session_type="wbtb",
                duration_seconds=90.0,
                offset_seconds=20.0,
                chunk_seconds=30.0,
                delivery="binaural",
                sample_rate=sr,
            ),
            20.0,
            0.1,
        ),
        (
            "power_nap_descent",
            render_power_nap(duration_minutes=2, sample_rate=sr),
            render_sleep_audio_slice(
                session_type="power_nap",
                duration_seconds=120.0,
                offset_seconds=5.0,
                chunk_seconds=15.0,
                sample_rate=sr,
            ),
            5.0,
            0.1,
        ),
        (
            "power_nap_arousal",
            render_power_nap(duration_minutes=2, sample_rate=sr),
            render_sleep_audio_slice(
                session_type="power_nap",
                duration_seconds=120.0,
                offset_seconds=95.0,
                chunk_seconds=20.0,
                sample_rate=sr,
            ),
            95.0,
            0.1,
        ),
        (
            "core_sleep",
            render_core_sleep(duration_hours=0.05, sample_rate=sr),
            render_sleep_audio_slice(
                session_type="core_sleep",
                duration_seconds=180.0,
                offset_seconds=40.0,
                chunk_seconds=20.0,
                sample_rate=sr,
            ),
            40.0,
            0.1,
        ),
        (
            "reality_check_bed_only",
            render_reality_check(interval_minutes=2.0, duration_hours=0.1, sample_rate=sr),
            render_sleep_audio_slice(
                session_type="reality_check",
                duration_seconds=360.0,
                offset_seconds=30.0,
                chunk_seconds=20.0,
                interval_minutes=2.0,
                sample_rate=sr,
            ),
            30.0,
            1.2,
        ),
        (
            "reality_check_with_cue",
            render_reality_check(interval_minutes=2.0, duration_hours=0.1, sample_rate=sr),
            render_sleep_audio_slice(
                session_type="reality_check",
                duration_seconds=360.0,
                offset_seconds=115.0,
                chunk_seconds=15.0,
                interval_minutes=2.0,
                sample_rate=sr,
            ),
            115.0,
            1.2,
        ),
    ]

    for label, full_stream, slice_stream, offset_s, max_db_tol in comparisons:
        full_pcm = _decode_stream(full_stream)
        slice_pcm = _decode_stream(slice_stream)
        i0 = int(round(offset_s * sr))
        span = full_pcm[i0 : i0 + len(slice_pcm)]
        rms_full = float(np.sqrt(np.mean(span**2)))
        rms_slice = float(np.sqrt(np.mean(slice_pcm**2)))
        db_diff = abs(20.0 * math.log10(max(rms_slice, 1e-9) / max(rms_full, 1e-9)))
        assert db_diff <= max_db_tol, f"{label}: RMS mismatch {db_diff:.3f} dB > {max_db_tol} dB"

    # Interior slice boundary continuity (no 20 ms amplitude dip between adjacent slices).
    s1 = _decode_stream(
        render_sleep_audio_slice(
            session_type="core_sleep",
            duration_seconds=120.0,
            offset_seconds=30.0,
            chunk_seconds=10.0,
            sample_rate=sr,
        )
    )
    s2 = _decode_stream(
        render_sleep_audio_slice(
            session_type="core_sleep",
            duration_seconds=120.0,
            offset_seconds=40.0,
            chunk_seconds=10.0,
            sample_rate=sr,
        )
    )
    edge_rms = float(np.sqrt(np.mean(np.concatenate([s1[-160:], s2[:160]]) ** 2)))
    mid_rms = float(np.sqrt(np.mean(s1[len(s1) // 2 - 160 : len(s1) // 2 + 160] ** 2)))
    assert abs(20.0 * math.log10(edge_rms / mid_rms)) < 0.05

    # HTTP response reports true rendered peak dBFS rather than a fixed literal.
    holder = {"user_id": "peak-check"}
    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder=holder)
    try:
        r_core = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "core_sleep",
                "duration_seconds": 180.0,
                "offset_seconds": 30.0,
                "chunk_seconds": 5.0,
                "sample_rate": sr,
            },
        )
        assert r_core.status_code == 200
        assert r_core.headers["x-fluctara-sleep-peak-dbfs"] == "-11.06"

        r_bed = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            json={
                "session_type": "reality_check",
                "duration_seconds": 360.0,
                "offset_seconds": 30.0,
                "chunk_seconds": 5.0,
                "interval_minutes": 2.0,
                "sample_rate": sr,
            },
        )
        assert r_bed.status_code == 200
        bed_dbfs = float(r_bed.headers["x-fluctara-sleep-peak-dbfs"])
        assert -36.0 <= bed_dbfs <= -22.0
    finally:
        engine.dispose()


def test_cross_origin_app_can_read_every_sleep_render_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CORS expose_headers exposes all three sleep render headers to a foreign app origin."""
    from fluctara.server import create_app

    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "sleep_cors.db"),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    app = create_app(cors_origins=["https://app.fluctara.test"])

    def _override_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user_id] = lambda: "cors-user"

    try:
        from fluctara.platform.auth import create_token
        from fluctara.server import _AUTH_SECRET

        token = create_token("cors-user", _AUTH_SECRET)
        client = TestClient(app)
        resp = client.post(
            SLEEP_AUDIO_RENDER_PATH,
            headers={
                "Origin": "https://app.fluctara.test",
                "Authorization": f"Bearer {token}",
            },
            json={
                "session_type": "core_sleep",
                "duration_seconds": 60.0,
                "offset_seconds": 0.0,
                "chunk_seconds": 1.0,
                "sample_rate": 8000,
            },
        )
        assert resp.status_code == 200
        assert resp.headers["access-control-allow-origin"] == "https://app.fluctara.test"
        exposed = {
            h.strip().lower()
            for h in resp.headers.get("access-control-expose-headers", "").split(",")
        }
        assert "x-fluctara-sleep-evidence-class" in exposed
        assert "x-fluctara-sleep-peak-dbfs" in exposed
        assert "x-fluctara-sleep-slice-seconds" in exposed
    finally:
        engine.dispose()


def test_overlapping_slices_are_sample_identical_across_all_six_modes() -> None:
    """Overlapping slices share identical PCM across all six modes and match full-session scale."""
    from fluctara.audio.pcm_stream import PcmWavStream
    from fluctara.sleep.sleep_audio import render_reality_check

    def _wav_int16(stream: PcmWavStream) -> np.ndarray:
        raw = b"".join(stream.iter_bytes())
        with wave.open(io.BytesIO(raw), "rb") as wf:
            return np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2")

    half = 15 * 8000 * 2
    for mode in (
        "sleep_induction",
        "rem_enhancement",
        "wbtb",
        "power_nap",
        "core_sleep",
        "reality_check",
    ):
        s1 = render_sleep_audio_slice(
            session_type=mode,
            duration_seconds=120.0,
            offset_seconds=30.0,
            chunk_seconds=30.0,
            sample_rate=8000,
        )
        s2 = render_sleep_audio_slice(
            session_type=mode,
            duration_seconds=120.0,
            offset_seconds=45.0,
            chunk_seconds=30.0,
            sample_rate=8000,
        )
        p1 = _wav_int16(s1)
        p2 = _wav_int16(s2)
        assert p1[half:].size == 240_000
        assert np.array_equal(p1[half:], p2[:half]), f"overlap mismatch in {mode}"

    # Short-session reality_check (single faded cue inside ramp) stays close to legacy full render.
    full_rc = _wav_int16(
        render_reality_check(interval_minutes=15.0, duration_hours=120.0 / 3600.0, sample_rate=8000)
    )
    slice0_rc = _wav_int16(
        render_sleep_audio_slice(
            session_type="reality_check",
            duration_seconds=120.0,
            offset_seconds=0.0,
            chunk_seconds=30.0,
            interval_minutes=15.0,
            sample_rate=8000,
        )
    )
    full_db = 20.0 * math.log10(max(int(np.max(np.abs(full_rc))), 1) / 32767.0)
    slice0_db = 20.0 * math.log10(max(int(np.max(np.abs(slice0_rc))), 1) / 32767.0)
    assert abs(full_db - slice0_db) < 3.0
    assert slice0_db <= full_db + 0.5

    # Long-session reality_check keeps quiet noise-bed slices well below cue slices.
    cue_slice = render_sleep_audio_slice(
        session_type="reality_check",
        duration_seconds=1800.0,
        offset_seconds=895.0,
        chunk_seconds=15.0,
        interval_minutes=15.0,
        sample_rate=8000,
    )
    bed_slice = render_sleep_audio_slice(
        session_type="reality_check",
        duration_seconds=1800.0,
        offset_seconds=300.0,
        chunk_seconds=15.0,
        interval_minutes=15.0,
        sample_rate=8000,
    )
    assert cue_slice.peak is not None and bed_slice.peak is not None
    assert cue_slice.peak > 0.18
    assert bed_slice.peak < 0.08


def test_reality_check_12s_http_overlapping_slices_are_sample_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Overlapping 12-second reality-check HTTP slices match sample-for-sample."""
    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder={"user_id": "u1"})
    try:
        r0 = client.post(
            "/api/v1/sleep/audio/render",
            json={
                "session_type": "reality_check",
                "duration_seconds": 12.0,
                "offset_seconds": 0.0,
                "chunk_seconds": 4.0,
                "interval_minutes": 15.0,
                "sample_rate": 8000,
            },
        )
        r1 = client.post(
            "/api/v1/sleep/audio/render",
            json={
                "session_type": "reality_check",
                "duration_seconds": 12.0,
                "offset_seconds": 1.0,
                "chunk_seconds": 4.0,
                "interval_minutes": 15.0,
                "sample_rate": 8000,
            },
        )
        assert r0.status_code == 200, r0.text
        assert r1.status_code == 200, r1.text
        with (
            wave.open(io.BytesIO(r0.content), "rb") as w0,
            wave.open(io.BytesIO(r1.content), "rb") as w1,
        ):
            s0 = np.frombuffer(w0.readframes(w0.getnframes()), dtype=np.int16)
            s1 = np.frombuffer(w1.readframes(w1.getnframes()), dtype=np.int16)
        overlap_start = 1 * 8000 * 2
        overlap_len = 3 * 8000 * 2
        assert np.array_equal(s0[overlap_start : overlap_start + overlap_len], s1[:overlap_len])
    finally:
        engine.dispose()


def test_reality_check_interval_floor_and_slice_local_cue_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject reality-check intervals below 0.5 minutes and bound 8-hour slice cue scheduling."""
    from fluctara.sleep.sleep_audio import (
        MIN_REALITY_INTERVAL_MINUTES,
        _reality_cue_peak,
        _reality_cues_for_slice,
        render_sleep_audio_slice,
    )

    client, _factory, engine = _sleep_client(tmp_path, monkeypatch, user_holder={"user_id": "u1"})
    try:
        bad = client.post(
            "/api/v1/sleep/audio/render",
            json={
                "session_type": "reality_check",
                "duration_seconds": 60.0,
                "offset_seconds": 0.0,
                "chunk_seconds": 4.0,
                "interval_minutes": 0.1,
                "sample_rate": 8000,
            },
        )
        assert bad.status_code == 422
    finally:
        engine.dispose()

    with pytest.raises(ValueError, match="interval_minutes"):
        render_sleep_audio_slice(
            session_type="reality_check",
            duration_seconds=60.0,
            offset_seconds=0.0,
            chunk_seconds=4.0,
            interval_minutes=MIN_REALITY_INTERVAL_MINUTES - 0.1,
            sample_rate=8000,
        )

    # 8-hour session at 0.5-min interval (960 total cues) only builds slice-overlapping cues.
    sr = 8000
    total_frames = int(8.0 * 3600.0 * sr)
    cues_bed, cue, interval, last_k = _reality_cues_for_slice(
        total_frames, 10 * sr, 4 * sr, 0.5, sr
    )
    assert cues_bed.starts.size == 0
    cues_hit, _, _, _ = _reality_cues_for_slice(total_frames, 29 * sr, 4 * sr, 0.5, sr)
    assert 1 <= cues_hit.starts.size <= 2

    # Exercise plateau and faded-cue branches of _reality_cue_peak.
    assert _reality_cue_peak(
        cue, total_frames=total_frames, interval=interval, last_k=last_k, session_ramp=5 * sr
    ) == pytest.approx(0.10, abs=1e-9)
    short_frames = 12 * sr
    _, short_cue, short_int, short_last = _reality_cues_for_slice(short_frames, 0, 4 * sr, 15.0, sr)
    faded_peak = _reality_cue_peak(
        short_cue,
        total_frames=short_frames,
        interval=short_int,
        last_k=short_last,
        session_ramp=int(0.4 * sr),
    )
    assert 0.0 < faded_peak <= 0.10
