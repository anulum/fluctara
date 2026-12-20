# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Grain library build tests
"""Hold the builder to reading exactly what a curation document says.

The value of a curation document is that a person can read it and see which
recordings were chosen and which spans of them; the value is lost the moment the
builder quietly does something the document does not say. These tests therefore
check the mechanical steps against measurable properties — a span really is the
span asked for, a resampled clip really is at the library's rate, a clip that
cannot be read stops the build rather than shortening it — and check that every
malformed document is refused rather than partly honoured.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
import soundfile

from fluctara.audio import ambient_grain_build
from fluctara.audio.ambient_grain_build import (
    GRAIN_CURATION_SCHEMA,
    GrainBuildError,
    build_library,
    downmix,
    read_clip,
    read_curation,
    resample,
)
from fluctara.audio.ambient_grains import TARGET_CLIP_RMS, GrainLibraryError, load_library

SOURCE_RATE = 44_100
LIBRARY_RATE = 48_000


def recording(path: Path, seconds: float, channels: int = 2, rate: int = SOURCE_RATE) -> Path:
    """Write a noise recording standing in for a field recording.

    Parameters
    ----------
    path:
        Destination file; the extension chooses the container.
    seconds:
        Length of the recording.
    channels:
        How many channels to write.
    rate:
        Sample rate to write at.

    Returns
    -------
    pathlib.Path
        The written path.
    """
    rng = np.random.default_rng(int(seconds * 1_000) + channels + rate)
    frames = int(seconds * rate)
    block = rng.uniform(-0.4, 0.4, (frames, channels))
    soundfile.write(str(path), block, rate)
    return path


def curation_document(path: Path, entries: list[Any], **changes: Any) -> Path:
    """Write a curation document and return its path.

    Parameters
    ----------
    path:
        Destination file.
    entries:
        The clip entries.
    changes:
        Top-level keys to override.

    Returns
    -------
    pathlib.Path
        The written path.
    """
    document: dict[str, Any] = {
        "schema_version": GRAIN_CURATION_SCHEMA,
        "library_id": "rain",
        "library_version": "2026.09.07",
        "sample_rate_hz": LIBRARY_RATE,
        "clips": entries,
    }
    document.update(changes)
    path.write_text(json.dumps(document))
    return path


def test_a_curation_becomes_a_library_at_the_declared_rate(tmp_path: Path) -> None:
    """Two recordings at 44.1 kHz build one 48 kHz library, level-matched."""
    first = recording(tmp_path / "rain one.wav", 2.0)
    second = recording(tmp_path / "rain two.ogg", 3.0)
    document = curation_document(
        tmp_path / "curation.json",
        [{"path": str(first)}, {"path": str(second), "start_seconds": 0.5, "end_seconds": 2.5}],
    )

    library = build_library(read_curation(document), tmp_path / "rain")
    loaded = load_library(tmp_path / "rain")

    assert loaded.sample_rate_hz == LIBRARY_RATE
    assert [clip.source_name for clip in loaded.clips] == [str(first), str(second)]
    assert loaded.clips[0].frame_count == pytest.approx(2.0 * LIBRARY_RATE, abs=2)
    assert loaded.clips[1].frame_count == pytest.approx(2.0 * LIBRARY_RATE, abs=2)
    assert loaded.samples_sha256 == library.samples_sha256
    for clip in loaded.clips:
        block = loaded.samples[clip.start_frame : clip.start_frame + clip.frame_count]
        assert float(np.sqrt(np.mean(np.square(block, dtype=np.float64)))) == pytest.approx(
            TARGET_CLIP_RMS, rel=1e-5
        )


def test_a_span_reads_the_span_that_was_asked_for(tmp_path: Path) -> None:
    """The chosen window, not the whole recording, enters the library."""
    source = recording(tmp_path / "long.wav", 6.0, channels=1)
    clip = read_clip(
        ambient_grain_build.CuratedClip(path=source, start_seconds=1.0, end_seconds=3.0),
        LIBRARY_RATE,
    )

    assert clip.shape[0] == pytest.approx(2.0 * LIBRARY_RATE, abs=2)


def test_a_span_running_past_the_end_stops_at_the_end(tmp_path: Path) -> None:
    """An end beyond the recording is truncated rather than refused."""
    source = recording(tmp_path / "short.wav", 2.0, channels=1)
    clip = read_clip(
        ambient_grain_build.CuratedClip(path=source, start_seconds=0.0, end_seconds=99.0),
        LIBRARY_RATE,
    )

    assert clip.shape[0] == pytest.approx(2.0 * LIBRARY_RATE, abs=2)


def test_a_span_starting_past_the_end_is_refused(tmp_path: Path) -> None:
    """A start beyond the recording names material that does not exist."""
    source = recording(tmp_path / "short.wav", 1.5, channels=1)

    with pytest.raises(GrainBuildError, match="starts past the end"):
        read_clip(
            ambient_grain_build.CuratedClip(path=source, start_seconds=9.0, end_seconds=None),
            LIBRARY_RATE,
        )


def test_a_span_shorter_than_the_minimum_is_refused(tmp_path: Path) -> None:
    """A fragment too short to offer more than one grain is not a clip."""
    source = recording(tmp_path / "short.wav", 2.0, channels=1)

    with pytest.raises(GrainBuildError, match="shorter than the minimum"):
        read_clip(
            ambient_grain_build.CuratedClip(path=source, start_seconds=0.0, end_seconds=0.4),
            LIBRARY_RATE,
        )


def test_source_duration_is_bounded_before_decoding_the_span(tmp_path: Path) -> None:
    """A one-hour WAV can supply a short clip. One additional frame rejects it."""
    source = recording(tmp_path / "long.wav", 2.0, channels=1)
    limit = int(ambient_grain_build.MAX_SOURCE_SECONDS * SOURCE_RATE)
    clip = ambient_grain_build.CuratedClip(path=source, start_seconds=0.0, end_seconds=2.0)
    expected = read_clip(clip, LIBRARY_RATE)
    # Extend the WAV with a sparse silent tail, retaining the first two seconds.
    with soundfile.SoundFile(str(source), "r+") as handle:
        handle.seek(limit - 1)
        handle.write(np.zeros(1, dtype=np.float32))
    assert soundfile.info(str(source)).frames == limit
    np.testing.assert_array_equal(read_clip(clip, LIBRARY_RATE), expected)

    with soundfile.SoundFile(str(source), "r+") as handle:
        handle.seek(limit)
        handle.write(np.zeros(1, dtype=np.float32))
    assert soundfile.info(str(source)).frames == limit + 1
    with pytest.raises(GrainBuildError, match="longer than the maximum"):
        read_clip(clip, LIBRARY_RATE)


def test_a_file_that_is_not_audio_is_refused(tmp_path: Path) -> None:
    """A decoder failure becomes a refusal without leaking its own text."""
    source = tmp_path / "notes.txt"
    source.write_text("this is not a recording")

    with pytest.raises(GrainBuildError, match="could not be decoded"):
        read_clip(
            ambient_grain_build.CuratedClip(path=source, start_seconds=0.0, end_seconds=None),
            LIBRARY_RATE,
        )


def test_silent_material_is_refused_by_the_library(tmp_path: Path) -> None:
    """A silent recording reaches the library's own refusal, not a division by zero."""
    source = tmp_path / "silence.wav"
    soundfile.write(str(source), np.zeros((2 * SOURCE_RATE, 1)), SOURCE_RATE)

    with pytest.raises(GrainLibraryError, match="silent"):
        read_clip(
            ambient_grain_build.CuratedClip(path=source, start_seconds=0.0, end_seconds=None),
            LIBRARY_RATE,
        )


def test_channels_are_averaged_and_a_mono_recording_passes_through() -> None:
    """Downmix averages, and leaves already-mono material untouched."""
    stereo = np.array([[1.0, -1.0], [0.5, 0.5]], dtype=np.float64)
    mono = np.array([0.25, -0.25], dtype=np.float64)

    np.testing.assert_allclose(downmix(stereo), [0.0, 0.5])
    np.testing.assert_array_equal(downmix(mono), mono)


@pytest.mark.parametrize(
    ("block", "message"),
    [
        (np.zeros((2, 2, 2), dtype=np.float64), "channel layout"),
        (np.zeros(0, dtype=np.float64), "no frames"),
    ],
)
def test_an_unusable_decoded_block_is_refused(block: npt.NDArray[np.float64], message: str) -> None:
    """A three-dimensional block and an empty one are both refused."""
    with pytest.raises(GrainBuildError, match=message):
        downmix(block)


def test_resampling_reaches_the_target_rate_and_is_skipped_when_it_need_not_run() -> None:
    """A conversion changes the length by the rate ratio; a no-op returns the input."""
    tone = np.sin(2.0 * np.pi * 220.0 * np.arange(SOURCE_RATE) / SOURCE_RATE)

    converted = resample(tone, SOURCE_RATE, LIBRARY_RATE)
    unchanged = resample(tone, SOURCE_RATE, SOURCE_RATE)

    assert converted.shape[0] == pytest.approx(LIBRARY_RATE, abs=2)
    assert unchanged is tone


def test_resampling_without_a_declared_rate_is_refused() -> None:
    """A recording whose header claims no rate cannot be converted."""
    with pytest.raises(GrainBuildError, match="no sample rate"):
        resample(np.zeros(8, dtype=np.float64), 0, LIBRARY_RATE)


def test_a_missing_curation_document_is_refused(tmp_path: Path) -> None:
    """The document is read from disk, so its absence is the first refusal."""
    with pytest.raises(GrainBuildError, match="does not exist"):
        read_curation(tmp_path / "absent.json")


def test_an_oversized_curation_document_is_refused(tmp_path: Path) -> None:
    """The document read is bounded before it is parsed."""
    path = tmp_path / "curation.json"
    path.write_text(" " * (ambient_grain_build.MAX_CURATION_BYTES + 1))

    with pytest.raises(GrainBuildError, match="too large"):
        read_curation(path)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{", "not valid JSON"),
        ("[]", "not an object"),
        ('{"schema_version": "other"}', "different schema"),
    ],
)
def test_a_curation_document_that_is_not_this_contract_is_refused(
    tmp_path: Path, content: str, message: str
) -> None:
    """Unparseable, non-object and foreign-schema documents all refuse."""
    path = tmp_path / "curation.json"
    path.write_text(content)

    with pytest.raises(GrainBuildError, match=message):
        read_curation(path)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"library_id": ""}, "no library identity"),
        ({"library_version": 1}, "no library version"),
        ({"sample_rate_hz": 22_050}, "sample rate"),
        ({"clips": []}, "names no recordings"),
    ],
)
def test_a_curation_document_missing_an_identity_field_is_refused(
    tmp_path: Path, changes: dict[str, Any], message: str
) -> None:
    """Identity, version, rate and clips are all required before any decode."""
    path = curation_document(tmp_path / "curation.json", [{"path": "a.wav"}], **changes)

    with pytest.raises(GrainBuildError, match=message):
        read_curation(path)


@pytest.mark.parametrize(
    ("clip", "message"),
    [
        ("not an object", "not an object"),
        ({"path": ""}, "names no recording"),
        ({"path": "a.wav", "start_seconds": "1"}, "non-numeric start"),
        ({"path": "a.wav", "start_seconds": True}, "non-numeric start"),
        ({"path": "a.wav", "start_seconds": -1.0}, "starts before the recording"),
        ({"path": "a.wav", "end_seconds": "3"}, "non-numeric end"),
        ({"path": "a.wav", "start_seconds": 2.0, "end_seconds": 1.0}, "ends before it starts"),
    ],
)
def test_a_malformed_clip_entry_is_refused(tmp_path: Path, clip: Any, message: str) -> None:
    """Each field of a clip entry is checked, so a partial entry cannot pass."""
    path = curation_document(tmp_path / "curation.json", [clip])

    with pytest.raises(GrainBuildError, match=message):
        read_curation(path)


def test_a_clip_entry_may_omit_its_span(tmp_path: Path) -> None:
    """Omitting both offsets means the whole recording, and is the common case."""
    path = curation_document(tmp_path / "curation.json", [{"path": "a.wav"}])

    curation = read_curation(path)

    assert curation.clips[0].start_seconds == 0.0
    assert curation.clips[0].end_seconds is None
