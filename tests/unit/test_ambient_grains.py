# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Grain library format tests
"""Hold the grain library to the promise a rendered receipt depends on.

A granular render is only checkable if the material it read is pinned, so these
tests are mostly about refusal: a library that has been edited, truncated,
substituted, or described by a manifest that no longer matches it must fail to
load rather than quietly render different audio under an unchanged name. The
three checks are exercised separately because they catch three different
tamperings — a swapped payload, a rewritten layout, and a hand-edited manifest.
"""

from __future__ import annotations

import hashlib
import json
import tracemalloc
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio import ambient_grains
from fluctara.audio.ambient_grains import (
    GRAIN_LIBRARY_SCHEMA,
    MANIFEST_NAME,
    SAMPLES_NAME,
    TARGET_CLIP_RMS,
    GrainClip,
    GrainLibraryError,
    load_library,
    normalise_clip,
    write_library,
)

RATE = 44_100


def material(frames: int, seed: int) -> npt.NDArray[np.float32]:
    """Return level-matched mono noise standing in for a field recording.

    Parameters
    ----------
    frames:
        Length in frames.
    seed:
        Generator seed, so each clip differs and every run agrees.

    Returns
    -------
    numpy.ndarray
        Mono float32 audio at the library's common level.
    """
    rng = np.random.default_rng(seed)
    return normalise_clip(rng.uniform(-1.0, 1.0, frames).astype(np.float32))


def build(directory: Path, clips: int = 2, frames: int = RATE + 1_000) -> Path:
    """Write a small library and return its directory.

    Parameters
    ----------
    directory:
        Where to place the library.
    clips:
        How many clips it holds.
    frames:
        Frames per clip.

    Returns
    -------
    pathlib.Path
        The library directory.
    """
    write_library(
        directory,
        library_id="rain",
        library_version="2026.09.07",
        sample_rate_hz=RATE,
        clips=[(f"Nature/rain {index}.ogg", material(frames, index)) for index in range(clips)],
    )
    return directory


def rewrite_manifest(directory: Path, **changes: object) -> None:
    """Edit a written manifest in place, as a tamperer would.

    Parameters
    ----------
    directory:
        The library directory.
    changes:
        Manifest keys to replace.
    """
    document = json.loads((directory / MANIFEST_NAME).read_bytes())
    document.update(changes)
    (directory / MANIFEST_NAME).write_text(json.dumps(document))


def test_noncontiguous_input_keeps_sample_order_and_ownership(tmp_path: Path) -> None:
    """Persist a reversed view in playback order and keep it independent of its source."""
    directory = tmp_path / "reverse"
    samples = material(RATE, 4)[::-1]
    expected = samples.tobytes()
    library = write_library(
        directory,
        library_id="reverse",
        library_version="1",
        sample_rate_hz=RATE,
        clips=[("rain", samples)],
    )
    samples.fill(0.0)
    assert library.samples.flags.c_contiguous
    assert library.samples.tobytes() == expected
    assert (directory / SAMPLES_NAME).read_bytes() == expected
    assert library.samples_sha256 == hashlib.sha256(expected).hexdigest()
    assert load_library(directory).samples.tobytes() == expected


def test_a_written_library_loads_back_identically(tmp_path: Path) -> None:
    """The material, the clip table and the digest survive the round trip."""
    written = write_library(
        tmp_path / "rain",
        library_id="rain",
        library_version="2026.09.07",
        sample_rate_hz=RATE,
        clips=[("Nature/rain 1.ogg", material(RATE, 1)), ("Nature/rain 2.ogg", material(RATE, 2))],
    )
    loaded = load_library(tmp_path / "rain")

    assert loaded.library_id == written.library_id
    assert loaded.library_version == written.library_version
    assert loaded.sample_rate_hz == RATE
    assert loaded.samples_sha256 == written.samples_sha256
    assert loaded.clips == written.clips
    assert loaded.total_frames == 2 * RATE
    assert loaded.duration_seconds() == pytest.approx(2.0)
    np.testing.assert_array_equal(loaded.samples, written.samples)


def test_the_clip_table_records_where_each_recording_came_from(tmp_path: Path) -> None:
    """Provenance and extent are readable without decoding the payload."""
    build(tmp_path / "rain", clips=3, frames=RATE)
    clips = load_library(tmp_path / "rain").clips

    assert [clip.source_name for clip in clips] == [
        "Nature/rain 0.ogg",
        "Nature/rain 1.ogg",
        "Nature/rain 2.ogg",
    ]
    assert [clip.start_frame for clip in clips] == [0, RATE, 2 * RATE]
    assert clips[0].document()["clip_id"] == "000"


def test_normalisation_puts_every_clip_at_one_level() -> None:
    """Clips recorded at different levels arrive at the library's level."""
    rng = np.random.default_rng(7)
    quiet = (rng.uniform(-1.0, 1.0, RATE) * 0.001).astype(np.float32)
    loud = (rng.uniform(-1.0, 1.0, RATE) * 0.5).astype(np.float32)

    for clip in (quiet, loud):
        levelled = normalise_clip(clip)
        assert float(np.sqrt(np.mean(np.square(levelled, dtype=np.float64)))) == pytest.approx(
            TARGET_CLIP_RMS, rel=1e-6
        )


def test_a_one_shot_is_refused_rather_than_limited() -> None:
    """Material that is one loud event does not granulate into a bed."""
    one_shot = np.zeros(RATE, dtype=np.float32)
    one_shot[100] = 1.0

    with pytest.raises(GrainLibraryError, match="peaks too high"):
        normalise_clip(one_shot)


@pytest.mark.parametrize(
    ("clip", "message"),
    [
        (np.zeros(0, dtype=np.float32), "empty"),
        (np.full(16, np.nan, dtype=np.float32), "non-finite"),
        (np.zeros(16, dtype=np.float32), "silent"),
    ],
)
def test_unusable_material_is_refused(clip: npt.NDArray[np.float32], message: str) -> None:
    """Empty, non-finite and silent clips never enter a library."""
    with pytest.raises(GrainLibraryError, match=message):
        normalise_clip(clip)


def test_a_library_is_not_written_over(tmp_path: Path) -> None:
    """An existing directory is refused, because a digest already names it."""
    build(tmp_path / "rain")

    with pytest.raises(GrainLibraryError, match="already exists"):
        build(tmp_path / "rain")


@pytest.mark.parametrize(
    ("clips", "rate", "message"),
    [
        ([("a", np.zeros(RATE, dtype=np.float32))], 22_050, "sample rate"),
        ([], RATE, "no clips"),
    ],
)
def test_a_library_needs_a_served_rate_and_material(
    tmp_path: Path,
    clips: list[tuple[str, npt.NDArray[np.float32]]],
    rate: int,
    message: str,
) -> None:
    """An unsupported rate and an empty curation are both refused."""
    with pytest.raises(GrainLibraryError, match=message):
        write_library(
            tmp_path / "rain",
            library_id="rain",
            library_version="2026.09.07",
            sample_rate_hz=rate,
            clips=clips,
        )


@pytest.mark.parametrize(
    ("clip", "message"),
    [
        (np.zeros((RATE, 2), dtype=np.float32), "not mono"),
        (np.zeros(RATE, dtype=np.float64), "not float32"),
        (np.zeros(16, dtype=np.float32), "shorter than the minimum"),
    ],
)
def test_material_of_the_wrong_shape_is_refused(
    tmp_path: Path, clip: npt.NDArray[np.float32], message: str
) -> None:
    """Stereo, wrong precision and too-short material never enter a library."""
    with pytest.raises(GrainLibraryError, match=message):
        write_library(
            tmp_path / "rain",
            library_id="rain",
            library_version="2026.09.07",
            sample_rate_hz=RATE,
            clips=[("a", clip)],
        )


def test_material_that_skipped_level_matching_is_refused(tmp_path: Path) -> None:
    """A caller cannot half-apply normalisation and still write a library."""
    with pytest.raises(GrainLibraryError, match="not at the library level"):
        write_library(
            tmp_path / "rain",
            library_id="rain",
            library_version="2026.09.07",
            sample_rate_hz=RATE,
            clips=[("a", np.full(RATE, 0.4, dtype=np.float32))],
        )


def test_more_material_than_the_maximum_is_refused(tmp_path: Path) -> None:
    """Reject one frame over the cumulative limit before creating a payload."""
    unit = material(RATE, 1)
    clips = [("rain", unit)] * (int(ambient_grains.MAX_LIBRARY_SECONDS) - 1)
    clips.append(("tail", material(RATE + 1, 2)))
    directory = tmp_path / "rain"
    with pytest.raises(GrainLibraryError, match="more material than the maximum"):
        write_library(
            directory, library_id="rain", library_version="1", sample_rate_hz=RATE, clips=clips
        )
    assert not directory.exists()


def test_a_substituted_payload_is_caught_by_the_digest(tmp_path: Path) -> None:
    """Different material under an unchanged manifest fails to load."""
    library = build(tmp_path / "rain")
    payload = np.frombuffer((library / SAMPLES_NAME).read_bytes(), dtype="<f4").copy()
    payload[0] = -payload[0] - 0.01
    (library / SAMPLES_NAME).write_bytes(payload.astype(np.float32).tobytes())

    with pytest.raises(GrainLibraryError, match="does not match its digest"):
        load_library(library)


def test_a_truncated_payload_is_caught_before_the_digest(tmp_path: Path) -> None:
    """A short payload is refused by length, not by an out-of-range read."""
    library = build(tmp_path / "rain")
    (library / SAMPLES_NAME).write_bytes((library / SAMPLES_NAME).read_bytes()[:-8])

    with pytest.raises(GrainLibraryError, match="length does not match"):
        load_library(library)


def test_a_hand_edited_peak_is_caught_although_the_digest_matches(tmp_path: Path) -> None:
    """The per-clip peak check catches a manifest edited without a rebuild."""
    library = build(tmp_path / "rain")
    document = json.loads((library / MANIFEST_NAME).read_bytes())
    document["clips"][1]["peak"] = 0.5
    (library / MANIFEST_NAME).write_text(json.dumps(document))

    with pytest.raises(GrainLibraryError, match="peak does not match"):
        load_library(library)


def test_a_payload_of_silence_is_refused_by_its_peak(tmp_path: Path) -> None:
    """A consistent library of silence still fails, because a peak of zero is unusable."""
    directory = tmp_path / "silence"
    directory.mkdir()
    payload = np.zeros(RATE, dtype=np.float32).tobytes()
    (directory / SAMPLES_NAME).write_bytes(payload)
    (directory / MANIFEST_NAME).write_text(
        json.dumps(
            {
                "schema_version": GRAIN_LIBRARY_SCHEMA,
                "library_id": "rain",
                "library_version": "2026.09.07",
                "sample_rate_hz": RATE,
                "samples_sha256": hashlib.sha256(payload).hexdigest(),
                "total_frames": RATE,
                "clips": [
                    GrainClip(
                        clip_id="000",
                        source_name="a",
                        start_frame=0,
                        frame_count=RATE,
                        peak=0.0,
                    ).document()
                ],
            }
        )
    )

    with pytest.raises(GrainLibraryError, match="outside the permitted range"):
        load_library(directory)


def test_a_payload_carrying_a_non_finite_sample_is_refused(tmp_path: Path) -> None:
    """A digest can be recomputed over corruption; the finiteness check cannot."""
    directory = tmp_path / "broken"
    directory.mkdir()
    samples = np.full(RATE, 0.1, dtype=np.float32)
    samples[5] = np.nan
    payload = samples.tobytes()
    (directory / SAMPLES_NAME).write_bytes(payload)
    (directory / MANIFEST_NAME).write_text(
        json.dumps(
            {
                "schema_version": GRAIN_LIBRARY_SCHEMA,
                "library_id": "rain",
                "library_version": "2026.09.07",
                "sample_rate_hz": RATE,
                "samples_sha256": hashlib.sha256(payload).hexdigest(),
                "total_frames": RATE,
                "clips": [
                    GrainClip(
                        clip_id="000", source_name="a", start_frame=0, frame_count=RATE, peak=0.1
                    ).document()
                ],
            }
        )
    )

    with pytest.raises(GrainLibraryError, match="non-finite"):
        load_library(directory)


def test_a_missing_payload_is_refused(tmp_path: Path) -> None:
    """A manifest without its material is not a library."""
    library = build(tmp_path / "rain")
    (library / SAMPLES_NAME).unlink()

    with pytest.raises(GrainLibraryError, match="no payload"):
        load_library(library)


def test_a_missing_manifest_is_refused(tmp_path: Path) -> None:
    """Material without a manifest is not a library either."""
    library = build(tmp_path / "rain")
    (library / MANIFEST_NAME).unlink()

    with pytest.raises(GrainLibraryError, match="no manifest"):
        load_library(library)


def test_an_oversized_manifest_is_refused(tmp_path: Path) -> None:
    """The manifest read is bounded before it is parsed."""
    library = build(tmp_path / "rain")
    (library / MANIFEST_NAME).write_text(" " * (ambient_grains.MAX_MANIFEST_BYTES + 1))

    with pytest.raises(GrainLibraryError, match="too large"):
        load_library(library)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{", "not valid JSON"),
        ("[]", "not an object"),
        ('{"schema_version": "other"}', "different schema"),
    ],
)
def test_a_manifest_that_is_not_this_contract_is_refused(
    tmp_path: Path, content: str, message: str
) -> None:
    """Unparseable, non-object and foreign-schema manifests all refuse."""
    library = build(tmp_path / "rain")
    (library / MANIFEST_NAME).write_text(content)

    with pytest.raises(GrainLibraryError, match=message):
        load_library(library)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"library_id": ""}, "no identity"),
        ({"library_version": 3}, "no version"),
        ({"sample_rate_hz": 8_000}, "sample rate"),
        ({"samples_sha256": "short"}, "no payload digest"),
        ({"clips": []}, "no clip table"),
        ({"total_frames": 0}, "declares no material"),
    ],
)
def test_a_manifest_missing_an_identity_field_is_refused(
    tmp_path: Path, changes: dict[str, object], message: str
) -> None:
    """Every field the loader relies on is checked before the payload is read."""
    library = build(tmp_path / "rain")
    rewrite_manifest(library, **changes)

    with pytest.raises(GrainLibraryError, match=message):
        load_library(library)


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("not an object", "not an object"),
        (
            {"clip_id": "", "source_name": "a", "start_frame": 0, "frame_count": 4, "peak": 0.1},
            "no identifier",
        ),
        (
            {"clip_id": "000", "source_name": "", "start_frame": 0, "frame_count": 4, "peak": 0.1},
            "no provenance",
        ),
        (
            {
                "clip_id": "000",
                "source_name": "a",
                "start_frame": "0",
                "frame_count": 4,
                "peak": 0.1,
            },
            "integer extent",
        ),
        (
            {"clip_id": "000", "source_name": "a", "start_frame": 0, "frame_count": 4, "peak": "x"},
            "no peak",
        ),
        (
            {"clip_id": "000", "source_name": "a", "start_frame": 8, "frame_count": 4, "peak": 0.1},
            "gap or an overlap",
        ),
        (
            {"clip_id": "000", "source_name": "a", "start_frame": 0, "frame_count": 0, "peak": 0.1},
            "clip is empty",
        ),
    ],
)
def test_a_malformed_clip_table_row_is_refused(tmp_path: Path, row: object, message: str) -> None:
    """Each field of a clip row is checked, so a partial row cannot pass."""
    library = build(tmp_path / "rain")
    rewrite_manifest(library, clips=[row])

    with pytest.raises(GrainLibraryError, match=message):
        load_library(library)


def test_a_duplicate_clip_identifier_is_refused(tmp_path: Path) -> None:
    """Two clips under one identifier would make provenance ambiguous."""
    library = build(tmp_path / "rain")
    document = json.loads((library / MANIFEST_NAME).read_bytes())
    document["clips"][1]["clip_id"] = document["clips"][0]["clip_id"]
    (library / MANIFEST_NAME).write_text(json.dumps(document))

    with pytest.raises(GrainLibraryError, match="not unique"):
        load_library(library)


def test_a_clip_table_that_stops_short_is_refused(tmp_path: Path) -> None:
    """A table covering less than the declared material leaves frames unowned."""
    library = build(tmp_path / "rain")
    document = json.loads((library / MANIFEST_NAME).read_bytes())
    document["clips"] = document["clips"][:1]
    (library / MANIFEST_NAME).write_text(json.dumps(document))

    with pytest.raises(GrainLibraryError, match="does not cover"):
        load_library(library)


def test_library_loads_at_the_limit_and_refuses_one_extra_frame(tmp_path: Path) -> None:
    """Round-trip a full library, then reject excess frames before opening the payload."""
    library = tmp_path / "rain"
    unit = material(RATE, 1)
    count = int(ambient_grains.MAX_LIBRARY_SECONDS)
    digest = write_library(
        library,
        library_id="rain",
        library_version="1",
        sample_rate_hz=RATE,
        clips=[("rain", unit)] * count,
    ).samples_sha256
    loaded = load_library(library)
    assert loaded.samples_sha256 == digest
    assert loaded.samples.size == count * RATE
    np.testing.assert_array_equal(loaded.samples[-RATE:], unit)

    document = json.loads((library / MANIFEST_NAME).read_bytes())
    document["clips"][-1]["frame_count"] += 1
    rewrite_manifest(library, clips=document["clips"], total_frames=count * RATE + 1)
    (library / SAMPLES_NAME).unlink()
    with pytest.raises(GrainLibraryError, match="more material than the maximum"):
        load_library(library)


def test_oversized_disk_payload_is_rejected_without_reading_it_all(tmp_path: Path) -> None:
    """A tiny declared library cannot make its loader allocate a large file."""
    directory = build(tmp_path / "oversized", clips=1)
    with (directory / SAMPLES_NAME).open("r+b") as payload:
        payload.truncate(32 * 1024 * 1024)
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        before = tracemalloc.get_traced_memory()[0]
        with pytest.raises(GrainLibraryError, match="payload length"):
            load_library(directory)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak - before < 2 * 1024 * 1024


@pytest.mark.parametrize("kind", ["nan", "infinity", "excessive-crest"])
def test_writer_rejects_unloadable_material_before_creating_files(
    tmp_path: Path, kind: str
) -> None:
    """A caller bypassing normalisation cannot persist an unusable library."""
    samples = material(RATE, 4)
    if kind == "excessive-crest":
        samples[:] = 0
        samples[0] = TARGET_CLIP_RMS * np.sqrt(RATE)
    else:
        samples[0] = np.nan if kind == "nan" else np.inf
    destination = tmp_path / "invalid"
    with pytest.raises(GrainLibraryError):
        write_library(
            destination,
            library_id="rain",
            library_version="1",
            sample_rate_hz=RATE,
            clips=[("rain.wav", samples)],
        )
    assert not destination.exists()


@pytest.mark.parametrize(
    ("library_id", "library_version", "source_name", "message"),
    [
        ("", "1", "rain.wav", "identity and version must not be empty"),
        ("rain", "", "rain.wav", "identity and version must not be empty"),
        ("rain", "1", "", "clip has no provenance"),
    ],
)
def test_writer_rejects_empty_identity_version_or_clip_provenance(
    tmp_path: Path,
    library_id: str,
    library_version: str,
    source_name: str,
    message: str,
) -> None:
    """Empty library identity, version, or clip source name is refused before writing."""
    destination = tmp_path / "missing-metadata"
    with pytest.raises(GrainLibraryError, match=message):
        write_library(
            destination,
            library_id=library_id,
            library_version=library_version,
            sample_rate_hz=RATE,
            clips=[(source_name, material(RATE, 7))],
        )
    assert not destination.exists()
