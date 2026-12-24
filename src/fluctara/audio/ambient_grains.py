# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Pinned recorded material a granular ambient source draws from
"""The recorded material a granular source reads, pinned so a render is checkable.

A procedural generator needs nothing but a seed, and that is exactly why its
output sounded like a machine: the timbre of rain cannot be derived, only
recorded. A granular source takes its timbre from real recordings and keeps
determinism by making *which* fragment plays *when* a pure function of the seed
and the absolute frame. This module owns the first half of that arrangement —
the material.

Why the material is a governed artefact rather than a directory of files. The
transport binds `pcm_sha256` to a request, and a listener can therefore check
that the audio delivered is the audio the receipt describes. That property
survives the move to recorded material only if the recordings themselves are
pinned: same seed, same frames, same library, same samples. A library is
consequently one immutable directory with a digest over its payload, and the
digest belongs in the source identity. Swap a recording and the library version
changes; nothing silently renders different audio under an unchanged name.

Layout. Two files, chosen so neither needs a hand-rolled binary parser:

    manifest.json   the schema, the identity, the sample rate, the clip table
    samples.f32     every clip's audio, mono, little-endian float32, back to back

The clip table tiles the payload exactly — no gap, no overlap, no padding — and
`load_library` refuses a manifest that does not. That is the same discipline
`plan_blocks` applies to a span, for the same reason: a gap is silence nobody
declared, and an overlap is material counted twice.

Level. Clips arrive from different recordings at different distances and
different decades of gain staging; played back to back at their native levels a
bed lurches. Every clip is therefore normalised to `TARGET_CLIP_RMS` when the
library is built, so the material is level-matched before any grain is cut and
whatever dynamics the bed has come from the render rather than from an accident
of which file a grain landed in.

Boundaries. This module stores and verifies; it does not decode, resample, or
choose. Reading `.ogg`, `.wav` or anything else, and deciding which recordings
belong to a texture, are the builder tool's work — a curatorial act that stays
visible in the manifest's provenance rather than being guessed by code. Nothing
here asserts a right to use the material it holds: licensing is recorded outside
this format and a library built from unlicensed recordings is development
material whatever the manifest says.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from fluctara.canonical import document_json

#: Contract identity. A change to the layout or the checks requires a new one.
GRAIN_LIBRARY_SCHEMA: Final = "fluctara.ambient-grain-library.v1"

#: Manifest file name inside a library directory.
MANIFEST_NAME: Final = "manifest.json"

#: Payload file name inside a library directory.
SAMPLES_NAME: Final = "samples.f32"

#: Sample rates a library may declare, matching what the transport serves.
SUPPORTED_SAMPLE_RATES: Final = (44_100, 48_000)

#: Longest library the loader will read, in seconds of material.
#:
#: The payload is held in memory as float32, so ten minutes costs 115 MB at
#: 48 kHz. Granular beds need far less than that — a minute of well-chosen rain
#: outlasts a listener's ability to notice — and the bound is here for the same
#: reason `MAX_PACKAGE_SAMPLES` is: to cap what one input can make the process
#: allocate.
MAX_LIBRARY_SECONDS: Final = 600.0

#: Shortest clip that may enter a library, in seconds.
#:
#: A grain is a fragment of a clip and a clip must offer more than one fragment,
#: or every grain cut from it is the same fragment and the texture becomes a
#: loop at the grain rate.
MIN_CLIP_SECONDS: Final = 1.0

#: Level every clip is normalised to, as a linear RMS. −34 dBFS.
#:
#: Chosen from measurement, not from taste. Together with `MAX_CLIP_PEAK` it
#: fixes the largest crest factor a clip may have and still be admitted, at
#: 20·log10(0.98 / 0.02) ≈ 33.8 dB. The reference recordings measured on
#: 2026-09-07 — rain, stream, ocean, forest, wind and night ambience — ran from
#: 13.3 dB (steady rain) to 29.6 dB (a creek with splashes), so the ceiling
#: admits natural ambience with room to spare while still refusing a one-shot,
#: which reaches 46 dB for a single impulse in a second of near silence.
#:
#: Ambience with thirty decibels of crest cannot also carry a high RMS without
#: clipping, so a low common level is what level-matching such material means. A
#: bed's playback level is set by the mix's declared bed gain, not by how loud
#: the material was stored, and float32 loses nothing at this level.
TARGET_CLIP_RMS: Final = 0.02

#: Largest peak a normalised clip may carry.
#:
#: Below unity so the material itself never sits at the ceiling; what a render
#: is allowed to reach is the headroom module's decision, not this one's.
MAX_CLIP_PEAK: Final = 0.98

#: Largest crest factor a clip may carry under `TARGET_CLIP_RMS` and `MAX_CLIP_PEAK`.
MAX_ADMITTED_CREST_LINEAR: Final = MAX_CLIP_PEAK / TARGET_CLIP_RMS

#: Explicit epistemic boundary distinguishing material crest from session peak bounds.
GRAIN_LIBRARY_CREST_AUTHORITY: Final = "material_crest_statistic_not_session_peak_bound"

#: Largest manifest the loader will read, in bytes.
MAX_MANIFEST_BYTES: Final = 1_048_576


class GrainLibraryError(Exception):
    """A library that may not be written or trusted, stated without native detail."""


@dataclass(frozen=True)
class GrainClip:
    """One recording's place in the payload.

    Attributes
    ----------
    clip_id : str
        Stable identifier, unique within the library.
    source_name : str
        Provenance as supplied by the builder — normally the path the recording
        came from, relative to the collection it was curated out of.
    start_frame : int
        First frame of this clip within the payload.
    frame_count : int
        Number of frames belonging to this clip.
    peak : float
        Largest absolute sample in the clip, as stored. Verified on load, so a
        hand-edited manifest is caught even though the payload digest matches.
    """

    clip_id: str
    source_name: str
    start_frame: int
    frame_count: int
    peak: float

    def document(self) -> dict[str, Any]:
        """Return this clip's manifest entry.

        Returns
        -------
        dict[str, Any]
            The clip table row, with numbers left as numbers.
        """
        return {
            "clip_id": self.clip_id,
            "source_name": self.source_name,
            "start_frame": self.start_frame,
            "frame_count": self.frame_count,
            "peak": self.peak,
        }

    def crest_factor_linear(self, target_clip_rms: float = TARGET_CLIP_RMS) -> float:
        """Return this clip's linear crest factor against ``target_clip_rms``.

        Parameters
        ----------
        target_clip_rms : float
            Declared normalisation RMS in linear units.

        Returns
        -------
        float
            ``peak / target_clip_rms``, or ``0.0`` if ``target_clip_rms`` is not
            finite and positive.
        """
        if not math.isfinite(target_clip_rms) or target_clip_rms <= 0.0:
            return 0.0
        return self.peak / target_clip_rms

    def crest_factor_db(self, target_clip_rms: float = TARGET_CLIP_RMS) -> float:
        """Return this clip's crest factor in decibels against ``target_clip_rms``.

        Parameters
        ----------
        target_clip_rms : float
            Declared normalisation RMS in linear units.

        Returns
        -------
        float
            ``20 * log10(peak / target_clip_rms)``, or ``-inf`` when non-positive.
        """
        ratio = self.crest_factor_linear(target_clip_rms)
        return 20.0 * math.log10(ratio) if ratio > 0.0 else float("-inf")


@dataclass(frozen=True)
class GrainLibraryCrest:
    """Published level and crest summary for a verified grain library.

    Separates the deterministic manifest peak crest (``max(clip.peak) / target_clip_rms``)
    from the measured payload RMS crest. Neither figure is a hard worst-case
    peak bound over arbitrary future sessions.
    """

    target_clip_rms_linear: float
    target_clip_rms_dbfs: float
    material_peak_linear: float
    material_peak_dbfs: float
    material_crest_factor_linear: float
    material_crest_factor_db: float
    measured_rms_linear: float
    measured_rms_dbfs: float
    measured_crest_factor_linear: float
    measured_crest_factor_db: float
    authority: str = GRAIN_LIBRARY_CREST_AUTHORITY

    def document(self) -> dict[str, Any]:
        """Return the crest summary as a JSON-ready mapping."""
        return {
            "target_clip_rms_linear": self.target_clip_rms_linear,
            "target_clip_rms_dbfs": self.target_clip_rms_dbfs,
            "material_peak_linear": self.material_peak_linear,
            "material_peak_dbfs": self.material_peak_dbfs,
            "material_crest_factor_linear": self.material_crest_factor_linear,
            "material_crest_factor_db": self.material_crest_factor_db,
            "measured_rms_linear": self.measured_rms_linear,
            "measured_rms_dbfs": self.measured_rms_dbfs,
            "measured_crest_factor_linear": self.measured_crest_factor_linear,
            "measured_crest_factor_db": self.measured_crest_factor_db,
            "authority": self.authority,
        }


@dataclass(frozen=True)
class GrainLibrary:
    """A verified library: its identity, its clip table, and its material.

    Attributes
    ----------
    library_id : str
        Which material this is, e.g. the texture it was curated for.
    library_version : str
        Which curation this is. Any change to the recordings, their order, or
        their level requires a new version — the digest will differ regardless.
    sample_rate_hz : int
        The rate the material is stored at, and the only rate it may serve.
    samples_sha256 : str
        Hex digest over the payload file, part of a granular source's identity.
    clips : tuple[GrainClip, ...]
        The clip table, in payload order, tiling the payload exactly.
    samples : npt.NDArray[np.float32]
        The material itself, mono float32, one contiguous array.
    target_clip_rms : float
        Desired root mean square level of each grain.
    """

    library_id: str
    library_version: str
    sample_rate_hz: int
    samples_sha256: str
    clips: tuple[GrainClip, ...]
    samples: npt.NDArray[np.float32]
    target_clip_rms: float = TARGET_CLIP_RMS

    @property
    def total_frames(self) -> int:
        """Return the number of frames of material the library holds.

        Returns
        -------
        int
            Length of the payload in frames.
        """
        return int(self.samples.shape[0])

    def duration_seconds(self) -> float:
        """Return how much material the library holds, in seconds.

        Returns
        -------
        float
            Payload length divided by the declared sample rate.
        """
        return self.total_frames / self.sample_rate_hz

    @property
    def material_peak_linear(self) -> float:
        """Return the largest recorded clip peak across the library."""
        return max((clip.peak for clip in self.clips), default=0.0)

    @property
    def material_crest_factor_linear(self) -> float:
        """Return ``material_peak_linear / target_clip_rms``."""
        if not math.isfinite(self.target_clip_rms) or self.target_clip_rms <= 0.0:
            return 0.0
        return self.material_peak_linear / self.target_clip_rms

    @property
    def material_crest_factor_db(self) -> float:
        """Return the deterministic material crest factor in decibels."""
        ratio = self.material_crest_factor_linear
        return 20.0 * math.log10(ratio) if ratio > 0.0 else float("-inf")

    @property
    def measured_rms_linear(self) -> float:
        """Return the measured payload RMS accumulated in float64."""
        if self.samples.size == 0:
            return 0.0
        return _clip_rms(self.samples)

    def crest(self) -> GrainLibraryCrest:
        """Return the published material and measured crest summary.

        Returns
        -------
        GrainLibraryCrest
            Deterministic material crest from clip peaks plus measured payload
            RMS crest, annotated with ``GRAIN_LIBRARY_CREST_AUTHORITY``.
        """
        target_rms = self.target_clip_rms
        peak = self.material_peak_linear
        material_crest = self.material_crest_factor_linear
        measured_rms = self.measured_rms_linear
        measured_crest = peak / measured_rms if measured_rms > 0.0 else 0.0

        def _to_db(value: float) -> float:
            """Convert a positive amplitude to decibels and return negative infinity otherwise."""
            return 20.0 * math.log10(value) if value > 0.0 else float("-inf")

        return GrainLibraryCrest(
            target_clip_rms_linear=target_rms,
            target_clip_rms_dbfs=_to_db(target_rms),
            material_peak_linear=peak,
            material_peak_dbfs=_to_db(peak),
            material_crest_factor_linear=material_crest,
            material_crest_factor_db=_to_db(material_crest),
            measured_rms_linear=measured_rms,
            measured_rms_dbfs=_to_db(measured_rms),
            measured_crest_factor_linear=measured_crest,
            measured_crest_factor_db=_to_db(measured_crest),
        )


def _clip_peak(samples: npt.NDArray[np.float32]) -> float:
    """Return the largest absolute sample, exactly and independent of order.

    Parameters
    ----------
    samples : npt.NDArray[np.float32]
        Mono float32 audio.

    Returns
    -------
    float
        The peak, widened to float64 without rounding. A maximum is exact and
        order-independent, which is what lets the manifest be checked for
        equality rather than for closeness.
    """
    return float(np.max(np.abs(samples)))


def _clip_rms(samples: npt.NDArray[np.float32]) -> float:
    """Return the root-mean-square level of a clip.

    Parameters
    ----------
    samples : npt.NDArray[np.float32]
        Mono float32 audio.

    Returns
    -------
    float
        RMS accumulated in float64. Used while building a library, never
        persisted: a sum depends on its summation order, so it is not a quantity
        a loader could check for equality.
    """
    return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))


def normalise_clip(samples: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
    """Scale a clip to the library's common level.

    Parameters
    ----------
    samples : npt.NDArray[np.float32]
        Mono float32 audio, at whatever level it was recorded.

    Returns
    -------
    npt.NDArray[np.float32]
        The same audio scaled so its RMS is `TARGET_CLIP_RMS`.

    Raises
    ------
    GrainLibraryError
        If the clip is silent, carries a non-finite sample, or has a crest
        factor so high that matching the level would push its peak past
        `MAX_CLIP_PEAK`. The last case is a real refusal rather than a
        limiter: a clip that is one loud event and otherwise nothing is a
        one-shot, and one-shots do not granulate into a bed.
    """
    if samples.size == 0:
        raise GrainLibraryError("clip is empty")
    if not np.all(np.isfinite(samples)):
        raise GrainLibraryError("clip carries a non-finite sample")
    rms = _clip_rms(samples)
    if rms <= 0.0:
        raise GrainLibraryError("clip is silent")
    scaled = (samples.astype(np.float64) * (TARGET_CLIP_RMS / rms)).astype(np.float32)
    peak = _clip_peak(scaled)
    if peak > MAX_CLIP_PEAK:
        raise GrainLibraryError("clip peaks too high once level-matched")
    return scaled


def write_library(
    directory: Path,
    *,
    library_id: str,
    library_version: str,
    sample_rate_hz: int,
    clips: list[tuple[str, npt.NDArray[np.float32]]],
) -> GrainLibrary:
    """Write a library directory from already decoded, level-matched material.

    Parameters
    ----------
    directory : Path
        Destination, which must not already exist. A library is immutable, and
        writing over one would silently change what an existing digest names.
    library_id : str
        Identity of the material.
    library_version : str
        Identity of this curation of it.
    sample_rate_hz : int
        Rate the material is stored at; one of `SUPPORTED_SAMPLE_RATES`.
    clips : list[tuple[str, npt.NDArray[np.float32]]]
        Provenance and mono float32 audio for each clip, in payload order. Each
        clip must already be normalised — `normalise_clip` is the builder's
        step, not this function's, so that a caller cannot half-apply it.

    Returns
    -------
    GrainLibrary
        The library as written, ready to render from without re-reading.

    Raises
    ------
    GrainLibraryError
        If the destination exists, the rate is unsupported, there are no clips,
        a clip is shorter than `MIN_CLIP_SECONDS`, the material exceeds
        `MAX_LIBRARY_SECONDS`, or a clip has invalid samples or level.
    """
    if sample_rate_hz not in SUPPORTED_SAMPLE_RATES:
        raise GrainLibraryError("library sample rate is not one the transport serves")
    if not clips:
        raise GrainLibraryError("library holds no clips")
    if not library_id or not library_version:
        raise GrainLibraryError("library identity and version must not be empty")
    if directory.exists():
        raise GrainLibraryError("library directory already exists")

    minimum_frames = int(MIN_CLIP_SECONDS * sample_rate_hz)
    maximum_frames = int(MAX_LIBRARY_SECONDS * sample_rate_hz)
    table: list[GrainClip] = []
    payload: list[npt.NDArray[np.float32]] = []
    start_frame = 0
    for index, (source_name, samples) in enumerate(clips):
        if not source_name:
            raise GrainLibraryError("clip has no provenance")
        if samples.ndim != 1:
            raise GrainLibraryError("clip is not mono")
        if samples.dtype != np.float32:
            raise GrainLibraryError("clip is not float32")
        if samples.shape[0] < minimum_frames:
            raise GrainLibraryError("clip is shorter than the minimum")
        if not np.all(np.isfinite(samples)):
            raise GrainLibraryError("clip carries a non-finite sample")
        if abs(_clip_rms(samples) - TARGET_CLIP_RMS) > 1e-6:
            raise GrainLibraryError("clip is not at the library level")
        peak = _clip_peak(samples)
        if peak > MAX_CLIP_PEAK:
            raise GrainLibraryError("clip peaks too high once level-matched")
        table.append(
            GrainClip(
                clip_id=f"{index:03d}",
                source_name=source_name,
                start_frame=start_frame,
                frame_count=int(samples.shape[0]),
                peak=peak,
            )
        )
        payload.append(samples)
        start_frame += int(samples.shape[0])
    if start_frame > maximum_frames:
        raise GrainLibraryError("library holds more material than the maximum")

    # All inputs are mono float32. Hash and write the same contiguous
    # storage returned to the caller without copying the entire library.
    material = np.concatenate(payload)
    payload_bytes = memoryview(material).cast("B")
    digest = hashlib.sha256(payload_bytes).hexdigest()
    document = {
        "schema_version": GRAIN_LIBRARY_SCHEMA,
        "library_id": library_id,
        "library_version": library_version,
        "sample_rate_hz": sample_rate_hz,
        "target_clip_rms": TARGET_CLIP_RMS,
        "samples_sha256": digest,
        "total_frames": start_frame,
        "clips": [clip.document() for clip in table],
    }

    directory.mkdir(parents=True)
    (directory / SAMPLES_NAME).write_bytes(payload_bytes)
    (directory / MANIFEST_NAME).write_bytes(document_json(document))
    return GrainLibrary(
        library_id=library_id,
        library_version=library_version,
        sample_rate_hz=sample_rate_hz,
        samples_sha256=digest,
        clips=tuple(table),
        samples=material,
    )


def _read_manifest(directory: Path) -> dict[str, Any]:
    """Read and shape-check a library manifest.

    Parameters
    ----------
    directory : Path
        The library directory.

    Returns
    -------
    dict[str, Any]
        The manifest document.

    Raises
    ------
    GrainLibraryError
        If the manifest is missing, oversized, unparseable, not an object, or
        does not declare this schema.
    """
    path = directory / MANIFEST_NAME
    if not path.is_file():
        raise GrainLibraryError("library has no manifest")
    with path.open("rb") as source:
        raw = source.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise GrainLibraryError("library manifest is too large")
    try:
        document = json.loads(raw)
    except ValueError as error:
        raise GrainLibraryError("library manifest is not valid JSON") from error
    if not isinstance(document, dict):
        raise GrainLibraryError("library manifest is not an object")
    if document.get("schema_version") != GRAIN_LIBRARY_SCHEMA:
        raise GrainLibraryError("library manifest declares a different schema")
    return document


def _read_clip_table(document: dict[str, Any]) -> tuple[GrainClip, ...]:
    """Read the clip table, checking that it tiles the payload exactly.

    Parameters
    ----------
    document : dict[str, Any]
        A manifest that has already passed `_read_manifest`.

    Returns
    -------
    tuple[GrainClip, ...]
        The clip table in payload order.

    Raises
    ------
    GrainLibraryError
        If the table is empty, malformed, holds a duplicate identifier, or
        leaves a gap, an overlap, or a remainder against `total_frames`.
    """
    rows = document.get("clips")
    if not isinstance(rows, list) or not rows:
        raise GrainLibraryError("library manifest has no clip table")
    total_frames = document.get("total_frames")
    if not isinstance(total_frames, int) or total_frames < 1:
        raise GrainLibraryError("library manifest declares no material")

    clips: list[GrainClip] = []
    identifiers: set[str] = set()
    expected_start = 0
    for row in rows:
        if not isinstance(row, dict):
            raise GrainLibraryError("clip table row is not an object")
        clip_id = row.get("clip_id")
        source_name = row.get("source_name")
        start_frame = row.get("start_frame")
        frame_count = row.get("frame_count")
        peak = row.get("peak")
        if not isinstance(clip_id, str) or not clip_id:
            raise GrainLibraryError("clip has no identifier")
        if not isinstance(source_name, str) or not source_name:
            raise GrainLibraryError("clip has no provenance")
        if not isinstance(start_frame, int) or not isinstance(frame_count, int):
            raise GrainLibraryError("clip has no integer extent")
        if not isinstance(peak, float):
            raise GrainLibraryError("clip has no peak")
        if clip_id in identifiers:
            raise GrainLibraryError("clip identifier is not unique")
        if start_frame != expected_start:
            raise GrainLibraryError("clip table leaves a gap or an overlap")
        if frame_count < 1:
            raise GrainLibraryError("clip is empty")
        identifiers.add(clip_id)
        clips.append(
            GrainClip(
                clip_id=clip_id,
                source_name=source_name,
                start_frame=start_frame,
                frame_count=frame_count,
                peak=peak,
            )
        )
        expected_start += frame_count
    if expected_start != total_frames:
        raise GrainLibraryError("clip table does not cover the declared material")
    return tuple(clips)


def load_library(directory: Path) -> GrainLibrary:
    """Read a library and prove it is the one its manifest describes.

    Three separate checks, because they catch three separate failures: the
    payload digest catches corrupted or substituted material, the clip table's
    tiling catches a manifest that describes a different layout, and the
    per-clip peaks catch a manifest edited by hand to match a payload that was
    never rebuilt.

    Parameters
    ----------
    directory : Path
        A library directory written by `write_library`.

    Returns
    -------
    GrainLibrary
        The verified library.

    Raises
    ------
    GrainLibraryError
        If any check fails. The message never carries a native path or a
        decoder's own text.
    """
    document = _read_manifest(directory)
    library_id = document.get("library_id")
    library_version = document.get("library_version")
    sample_rate_hz = document.get("sample_rate_hz")
    declared_digest = document.get("samples_sha256")
    raw_target_rms = document.get("target_clip_rms", TARGET_CLIP_RMS)
    if not isinstance(library_id, str) or not library_id:
        raise GrainLibraryError("library manifest has no identity")
    if not isinstance(library_version, str) or not library_version:
        raise GrainLibraryError("library manifest has no version")
    if sample_rate_hz not in SUPPORTED_SAMPLE_RATES:
        raise GrainLibraryError("library sample rate is not one the transport serves")
    if (
        isinstance(raw_target_rms, bool)
        or not isinstance(raw_target_rms, (int, float))
        or not math.isfinite(float(raw_target_rms))
        or not 0.0 < float(raw_target_rms) <= MAX_CLIP_PEAK
    ):
        raise GrainLibraryError("library manifest has invalid target_clip_rms")
    target_clip_rms = float(raw_target_rms)
    if not isinstance(declared_digest, str) or len(declared_digest) != 64:
        raise GrainLibraryError("library manifest has no payload digest")

    clips = _read_clip_table(document)
    total_frames = clips[-1].start_frame + clips[-1].frame_count
    if total_frames > int(MAX_LIBRARY_SECONDS * sample_rate_hz):
        raise GrainLibraryError("library holds more material than the maximum")

    payload_path = directory / SAMPLES_NAME
    if not payload_path.is_file():
        raise GrainLibraryError("library has no payload")
    # Bound the read itself: checking length after read_bytes would already
    # have allocated an arbitrary file, regardless of the manifest's limit.
    with payload_path.open("rb") as source:
        payload_bytes = source.read(total_frames * 4 + 1)
    if len(payload_bytes) != total_frames * 4:
        raise GrainLibraryError("library payload length does not match the clip table")
    if hashlib.sha256(payload_bytes).hexdigest() != declared_digest:
        raise GrainLibraryError("library payload does not match its digest")

    samples = np.frombuffer(payload_bytes, dtype="<f4").astype(np.float32)
    if not np.all(np.isfinite(samples)):
        raise GrainLibraryError("library payload carries a non-finite sample")
    for clip in clips:
        stored = samples[clip.start_frame : clip.start_frame + clip.frame_count]
        if _clip_peak(stored) != clip.peak:
            raise GrainLibraryError("clip peak does not match the payload")
        if clip.peak <= 0.0 or clip.peak > MAX_CLIP_PEAK:
            raise GrainLibraryError("clip peak is outside the permitted range")
    return GrainLibrary(
        library_id=library_id,
        library_version=library_version,
        sample_rate_hz=sample_rate_hz,
        samples_sha256=declared_digest,
        clips=clips,
        samples=samples,
        target_clip_rms=target_clip_rms,
    )
