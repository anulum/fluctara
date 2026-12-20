# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Turning curated recordings into a pinned grain library
"""Turn a reviewed list of recordings into a grain library.

Which recordings belong to a texture is a judgement, not a computation, and this
module is built around that. It reads a *curation document* — a small reviewable
JSON file naming each recording and the span of it that was chosen — and turns
exactly that into a library. Nothing here searches a directory, guesses from a
filename, or decides that a file called `thunder` is rain. If the material is
wrong, the curation document says so in one place and can be corrected without
rebuilding an argument list from memory.

The three mechanical steps between a recording and a library are here because
each is a decision that must be recorded rather than improvised:

* **Downmix.** A library is mono because the bed the transport mixes is mono.
  Channels are averaged, which is the conventional choice and the honest one to
  document: material recorded with a wide stereo field loses some of that width,
  and out-of-phase content partially cancels.
* **Resample.** A library serves exactly one rate. Sources at another rate are
  converted with a polyphase filter, so a 44.1 kHz recording can serve a 48 kHz
  library. Conversion adds no detail that was not recorded; it only makes the
  material addressable at the rate the render needs.
* **Level.** Each clip is normalised to the library's common level before it
  enters the payload, so the bed's dynamics come from the render.

Boundaries. This module decodes and prepares; it does not verify a right to use
what it decoded. A curation document can name any file on the machine, and the
resulting library is only as licensed as its sources are. That question is
settled outside the code, and a library built from material without a licence is
development material whatever its manifest says.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from math import gcd
from pathlib import Path
from typing import Any, Final

import numpy as np
import numpy.typing as npt
import soundfile
from scipy.signal import resample_poly

from fluctara.audio.ambient_grains import (
    MIN_CLIP_SECONDS,
    SUPPORTED_SAMPLE_RATES,
    GrainLibrary,
    normalise_clip,
    write_library,
)

#: Contract identity for a curation document.
GRAIN_CURATION_SCHEMA: Final = "fluctara.ambient-grain-curation.v1"

#: Largest curation document the builder will read, in bytes.
MAX_CURATION_BYTES: Final = 262_144

#: Largest single recording the builder will decode, in seconds.
#:
#: A curation entry names a span, so a long recording can still be used; this
#: bounds what one entry can make the decoder allocate before the span applies.
MAX_SOURCE_SECONDS: Final = 3_600.0


class GrainBuildError(Exception):
    """A curation that cannot be built, stated without native decoder detail."""


@dataclass(frozen=True)
class CuratedClip:
    """One reviewed decision about which recording, and how much of it, to use.

    Attributes
    ----------
    path : Path
        Where the recording is, as written in the curation document.
    start_seconds : float
        Offset into the recording at which the chosen span begins.
    end_seconds : float | None
        Offset at which it ends, or ``None`` for the rest of the recording.
    """

    path: Path
    start_seconds: float
    end_seconds: float | None


@dataclass(frozen=True)
class GrainCuration:
    """A whole reviewed library, before any audio has been read.

    Attributes
    ----------
    library_id : str
        Identity of the material being curated, normally the texture name.
    library_version : str
        Identity of this curation of it.
    sample_rate_hz : int
        Rate the library will be stored at.
    clips : tuple[CuratedClip, ...]
        The chosen recordings, in the order they will occupy the payload.
    """

    library_id: str
    library_version: str
    sample_rate_hz: int
    clips: tuple[CuratedClip, ...]


def _curated_clip(row: object) -> CuratedClip:
    """Read one clip entry from a curation document.

    Parameters
    ----------
    row : object
        A decoded JSON value expected to be a clip entry.

    Returns
    -------
    CuratedClip
        The entry.

    Raises
    ------
    GrainBuildError
        If the entry is not an object, names no path, or carries a span that is
        negative, non-finite, or empty.
    """
    if not isinstance(row, dict):
        raise GrainBuildError("curation clip is not an object")
    path = row.get("path")
    if not isinstance(path, str) or not path:
        raise GrainBuildError("curation clip names no recording")
    start_seconds = row.get("start_seconds", 0.0)
    end_seconds = row.get("end_seconds")
    if not isinstance(start_seconds, int | float) or isinstance(start_seconds, bool):
        raise GrainBuildError("curation clip has a non-numeric start")
    start = float(start_seconds)
    if not np.isfinite(start) or start < 0.0:
        raise GrainBuildError("curation clip starts before the recording")
    end: float | None = None
    if end_seconds is not None:
        if not isinstance(end_seconds, int | float) or isinstance(end_seconds, bool):
            raise GrainBuildError("curation clip has a non-numeric end")
        end = float(end_seconds)
        if not np.isfinite(end) or end <= start:
            raise GrainBuildError("curation clip ends before it starts")
    return CuratedClip(path=Path(path), start_seconds=start, end_seconds=end)


def read_curation(path: Path) -> GrainCuration:
    """Read and shape-check a curation document.

    Parameters
    ----------
    path : Path
        The curation document.

    Returns
    -------
    GrainCuration
        The reviewed decisions, with no audio read yet.

    Raises
    ------
    GrainBuildError
        If the document is missing, oversized, unparseable, declares another
        schema, or omits an identity, a version, a supported rate, or clips.
    """
    if not path.is_file():
        raise GrainBuildError("curation document does not exist")
    with path.open("rb") as source:
        raw = source.read(MAX_CURATION_BYTES + 1)
    if len(raw) > MAX_CURATION_BYTES:
        raise GrainBuildError("curation document is too large")
    try:
        document: Any = json.loads(raw)
    except ValueError as error:
        raise GrainBuildError("curation document is not valid JSON") from error
    if not isinstance(document, dict):
        raise GrainBuildError("curation document is not an object")
    if document.get("schema_version") != GRAIN_CURATION_SCHEMA:
        raise GrainBuildError("curation document declares a different schema")
    library_id = document.get("library_id")
    library_version = document.get("library_version")
    sample_rate_hz = document.get("sample_rate_hz")
    rows = document.get("clips")
    if not isinstance(library_id, str) or not library_id:
        raise GrainBuildError("curation document has no library identity")
    if not isinstance(library_version, str) or not library_version:
        raise GrainBuildError("curation document has no library version")
    if sample_rate_hz not in SUPPORTED_SAMPLE_RATES:
        raise GrainBuildError("curation sample rate is not one the transport serves")
    if not isinstance(rows, list) or not rows:
        raise GrainBuildError("curation document names no recordings")
    return GrainCuration(
        library_id=library_id,
        library_version=library_version,
        sample_rate_hz=int(sample_rate_hz),
        clips=tuple(_curated_clip(row) for row in rows),
    )


def downmix(block: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """Average a decoded block down to one channel.

    Parameters
    ----------
    block : npt.NDArray[np.float64]
        Decoded audio, either one-dimensional or frames-by-channels.

    Returns
    -------
    npt.NDArray[np.float64]
        Mono audio in float64.

    Raises
    ------
    GrainBuildError
        If the block has no frames or an unusable shape.
    """
    if block.ndim == 1:
        mono = block
    elif block.ndim == 2 and block.shape[1] >= 1:
        mono = block.mean(axis=1)
    else:
        raise GrainBuildError("recording has an unusable channel layout")
    if mono.size == 0:
        raise GrainBuildError("recording has no frames")
    return mono


def resample(
    mono: npt.NDArray[np.float64], source_rate_hz: int, target_rate_hz: int
) -> npt.NDArray[np.float64]:
    """Convert mono audio to the library's rate with a polyphase filter.

    Parameters
    ----------
    mono : npt.NDArray[np.float64]
        Mono audio in float64.
    source_rate_hz : int
        Rate the recording was decoded at.
    target_rate_hz : int
        Rate the library is stored at.

    Returns
    -------
    npt.NDArray[np.float64]
        The audio at the target rate, unchanged when the rates already agree.

    Raises
    ------
    GrainBuildError
        If either rate is not positive.
    """
    if source_rate_hz < 1 or target_rate_hz < 1:
        raise GrainBuildError("recording declares no sample rate")
    if source_rate_hz == target_rate_hz:
        return mono
    common = gcd(source_rate_hz, target_rate_hz)
    converted = resample_poly(mono, target_rate_hz // common, source_rate_hz // common)
    return np.asarray(converted, dtype=np.float64)


def read_clip(clip: CuratedClip, sample_rate_hz: int) -> npt.NDArray[np.float32]:
    """Decode one curated recording into level-matched mono at the library rate.

    Parameters
    ----------
    clip : CuratedClip
        The reviewed decision to read.
    sample_rate_hz : int
        Rate the library is stored at.

    Returns
    -------
    npt.NDArray[np.float32]
        Mono float32 audio, normalised to the library's common level.

    Raises
    ------
    GrainBuildError
        If the recording cannot be decoded, is longer than `MAX_SOURCE_SECONDS`,
        or the chosen span falls outside it or is shorter than
        `MIN_CLIP_SECONDS` once converted.

    Notes
    -----
    ``GrainLibraryError`` — If the span is silent or will not survive level
    matching.
    """
    try:
        with soundfile.SoundFile(str(clip.path)) as handle:
            source_rate_hz = int(handle.samplerate)
            available = int(handle.frames)
            if available > int(MAX_SOURCE_SECONDS * source_rate_hz):
                raise GrainBuildError("recording is longer than the maximum")
            start = int(clip.start_seconds * source_rate_hz)
            stop = available if clip.end_seconds is None else int(clip.end_seconds * source_rate_hz)
            if start >= available:
                raise GrainBuildError("curated span starts past the end of the recording")
            stop = min(stop, available)
            handle.seek(start)
            block = handle.read(frames=stop - start, dtype="float64", always_2d=False)
    except GrainBuildError:
        raise
    except (RuntimeError, OSError, ValueError) as error:
        raise GrainBuildError("recording could not be decoded") from error

    mono = resample(downmix(np.asarray(block, dtype=np.float64)), source_rate_hz, sample_rate_hz)
    if mono.size < int(MIN_CLIP_SECONDS * sample_rate_hz):
        raise GrainBuildError("curated span is shorter than the minimum")
    return normalise_clip(mono.astype(np.float32))


def build_library(curation: GrainCuration, directory: Path) -> GrainLibrary:
    """Decode a whole curation and write it as a library.

    Parameters
    ----------
    curation : GrainCuration
        The reviewed decisions.
    directory : Path
        Destination library directory, which must not already exist.

    Returns
    -------
    GrainLibrary
        The library as written.

    Notes
    -----
    ``GrainBuildError`` — If any recording cannot be read.

    ``GrainLibraryError`` — If the material cannot form a library.
    """
    clips = [(str(clip.path), read_clip(clip, curation.sample_rate_hz)) for clip in curation.clips]
    return write_library(
        directory,
        library_id=curation.library_id,
        library_version=curation.library_version,
        sample_rate_hz=curation.sample_rate_hz,
        clips=clips,
    )
