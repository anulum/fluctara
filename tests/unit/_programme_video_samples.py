# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid audiovisual programme sample factories
"""Small deterministic objects shared by the paid-video public-path tests."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.audio.tagging import SessionTags
from fluctara.audiovisual.film_manifest import VisualEnvelope, sha256_file
from fluctara.audiovisual.programme_video_plan import (
    ProgrammeVideoPlan,
    VideoPhase,
    closed_cycle,
)


def sample_plan(*, slug: str = "instant-calm", figure: str = "faraday") -> ProgrammeVideoPlan:
    """Return a two-second, low-resolution plan that uses the production path."""

    frames, exchanges, effective = closed_cycle(10.0)
    phase = VideoPhase("Stabilization", 60, 10.0, effective, frames, exchanges, 0.0)
    return ProgrammeVideoPlan(
        slug, "Instant Calm", "instant_calm", 1, figure, 160, 90, 30, (phase,)
    )


def sample_tags(build_sha256: str = "a" * 64) -> SessionTags:
    """Return deterministic tags suitable for a paid MP4."""

    return SessionTags(
        title="Instant Calm",
        programme_id="instant_calm",
        programme_version="2026-08-30",
        band="alpha",
        beat_hz=10.0,
        carrier_hz=432.0,
        duration_minutes=1,
        build_sha256=build_sha256,
        release_date="2026-08-30",
    )


def sample_wav(path: Path, seconds: int = 2) -> Path:
    """Write a quiet stereo source carrying a measurable 10 Hz difference."""

    time = np.arange(48_000 * seconds, dtype=np.float64) / 48_000
    left = 0.1 * np.sin(2 * np.pi * 220 * time)
    right = 0.1 * np.sin(2 * np.pi * 230 * time)
    path.write_bytes(stereo_to_wav_bytes(left, right, 48_000, 24))
    return path


def passing_envelope() -> VisualEnvelope:
    """Return a measured envelope inside the reviewed screening boundary."""

    return VisualEnvelope(60, 0.02, 0.03, 0.0, True)


def json_roundtrip(value: dict[str, object]) -> dict[str, object]:
    """Detach a nested JSON document from the module-level fixture cache."""

    loaded = json.loads(json.dumps(value))
    assert isinstance(loaded, dict)
    return loaded


def sample_release(audio: Path) -> dict[str, object]:
    """Return the reviewed-release fields needed by a small tool build."""

    return {
        "slug": "instant-calm",
        "band": "alpha",
        "beat_hz": 10.0,
        "carrier_hz": 432.0,
        "main_phase_starts_at_minute": 0.0,
        "formats": {
            "wav_48000_24": {
                "file": audio.name,
                "sha256": sha256_file(audio),
            }
        },
    }
