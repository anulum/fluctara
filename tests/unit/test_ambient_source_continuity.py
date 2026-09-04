# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ambient source continuity at browser sample rates
"""Exercise native source identity, absolute seeks and finite playback windows."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from fluctara.audio.soundscape_library import list_soundscape_sources
from fluctara.audio.synthesizer import AudioSynthesizer, ProceduralSoundscapeAssetParams

pytest.importorskip("fluctara_engine")

KINDS = ("rain", "forest", "stream", "ocean", "wind", "fire", "night")


@pytest.mark.parametrize("sample_rate", [44_100, 48_000])
@pytest.mark.parametrize("kind", KINDS)
def test_native_browser_rate_chunks_preserve_source_and_absolute_frames(
    kind: str, sample_rate: int
) -> None:
    source_id = f"procedural-gentle-{kind}"
    source = next(item for item in list_soundscape_sources() if item["source_id"] == source_id)
    engine = AudioSynthesizer(sample_rate)
    offset = 3 * sample_rate + 137
    count = 2 * sample_rate
    request = ProceduralSoundscapeAssetParams(
        source_id=source_id, start_frame=offset, frame_count=count
    )
    whole, manifest = engine.procedural_soundscape_asset(request)
    repeated, repeated_manifest = engine.procedural_soundscape_asset(request)
    split = sample_rate - 73
    first, _ = engine.procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(source_id=source_id, start_frame=offset, frame_count=split)
    )
    second, _ = engine.procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id=source_id, start_frame=offset + split, frame_count=count - split
        )
    )
    from_zero, _ = engine.procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(source_id=source_id, frame_count=offset + count)
    )

    assert whole.shape == (count,)
    assert np.isfinite(whole).all()
    assert np.max(np.abs(whole)) > 0
    np.testing.assert_array_equal(whole, repeated)
    np.testing.assert_array_equal(whole, np.concatenate((first, second)))
    np.testing.assert_array_equal(whole, from_zero[offset:])
    payload = whole.astype("<f4").tobytes()
    assert len(payload) == count * 4
    assert (
        hashlib.sha256(payload).digest()
        == hashlib.sha256(repeated.astype("<f4").tobytes()).digest()
    )
    assert manifest == repeated_manifest
    assert manifest["passed"] is True
    assert manifest["sample_rate_hz"] == sample_rate
    assert manifest["start_frame"] == offset
    assert manifest["frame_count"] == count
    for key in (
        "source_id",
        "version",
        "seed",
        "generator_algorithm",
        "approved_use_window_seconds",
    ):
        assert manifest["source"][key] == source[key]


@pytest.mark.parametrize("sample_rate", [44_100, 48_000])
@pytest.mark.parametrize("kind", KINDS)
def test_native_source_window_accepts_last_frame_and_rejects_overrun(
    kind: str, sample_rate: int
) -> None:
    source_id = f"procedural-gentle-{kind}"
    source = next(item for item in list_soundscape_sources() if item["source_id"] == source_id)
    last_frame = source["approved_use_window_seconds"] * sample_rate - 1
    engine = AudioSynthesizer(sample_rate)
    samples, manifest = engine.procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(source_id=source_id, start_frame=last_frame, frame_count=1)
    )
    assert samples.shape == (1,)
    assert np.isfinite(samples).all()
    assert manifest["passed"] is True
    with pytest.raises(ValueError, match="soundscape_render_exceeds_approved_use_window"):
        engine.procedural_soundscape_asset(
            ProceduralSoundscapeAssetParams(
                source_id=source_id, start_frame=last_frame, frame_count=2
            )
        )
