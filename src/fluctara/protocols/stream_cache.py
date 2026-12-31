# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stream cache
"""On-disk cache of rendered protocol WAVs for Range-served streaming.

A full-length session (up to an hour) is hundreds of megabytes, and an
``<audio>`` element issues several Range requests across playback. Rendering
once to a file and serving it via a Range-aware response keeps memory bounded
and makes seeking work. The render is written block by block
(:func:`fluctara.protocols.templates.protocol_template_stream`), so memory does not
grow with the file, and one render per key runs at a time in this process: Range
requests that arrive together wait for it instead of rendering the same file again.
Files are keyed by their exact render parameters, so identical requests reuse the
same file; stale files are pruned by age. All files together stay within a size: a render
first reserves its place, and the files that nobody asked for longest make room.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Literal

from fluctara.protocols.templates import protocol_template_stream

DEFAULT_CACHE_BYTES = 8 * 1024**3
"""Size of all cached files together, unless ``FLUCTARA_STREAM_CACHE_MAX_BYTES`` names one."""
IN_USE_S = 60.0
"""A file asked for within this time is being served and does not make room."""

_locks_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}
_room = threading.Lock()
_reserved: dict[str, int] = {}


class StreamCacheFull(RuntimeError):
    """Files in use and renders in progress leave no room for another file."""


def _render_lock(key: str) -> threading.Lock:
    """Return the lock that serialises renders of one cache key in this process."""
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def cache_dir() -> Path:
    """Resolve (and create) the stream cache directory."""
    base = os.environ.get("FLUCTARA_STREAM_CACHE_DIR") or os.path.join(
        tempfile.gettempdir(), "fluctara_stream_cache"
    )
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_limit() -> int:
    """Return how many bytes all cached files may take together."""
    configured = os.environ.get("FLUCTARA_STREAM_CACHE_MAX_BYTES", "").strip()
    return int(configured) if configured else DEFAULT_CACHE_BYTES


def _by_last_use(cache: Path) -> list[tuple[float, int, Path]]:
    """Return when each cached file was asked for last, its size and its path, oldest first."""
    files = []
    for entry in cache.glob("*.wav"):
        # Another server process may use the same directory and delete a file in between.
        with suppress(FileNotFoundError):
            found = entry.stat()
            files.append((found.st_mtime, found.st_size, entry))
    return sorted(files)


@contextmanager
def _place(cache: Path, key: str, size: int) -> Iterator[None]:
    """Hold ``size`` bytes for a render, deleting the files unused longest to make room.

    Raises :class:`StreamCacheFull`, and deletes nothing, when the files in use and the other
    renders leave too little.
    """
    with _room:
        files = _by_last_use(cache)
        free = cache_limit() - sum(taken for _, taken, _ in files) - sum(_reserved.values())
        in_use_since = time.time() - IN_USE_S
        idle = [(taken, entry) for used, taken, entry in files if used <= in_use_since]
        if free + sum(taken for taken, _ in idle) < size:
            raise StreamCacheFull("no room for another stream")
        for taken, entry in idle:
            if free >= size:
                break
            entry.unlink(missing_ok=True)
            free += taken
        _reserved[key] = size
    try:
        yield
    finally:
        with _room:
            del _reserved[key]


def _key(
    protocol_id: str,
    duration_s: float | None,
    sample_rate: int,
    bit_depth: Literal[16, 24, 32],
    amplitude_scale: float,
) -> str:
    """Return the cache key of one set of render parameters."""
    raw = f"{protocol_id}|{duration_s}|{sample_rate}|{bit_depth}|{amplitude_scale}"
    return hashlib.sha256(raw.encode()).hexdigest()


def render_to_cache(
    protocol_id: str,
    *,
    duration_s: float | None,
    sample_rate: int,
    bit_depth: Literal[16, 24, 32],
    amplitude_scale: float,
) -> Path:
    """Render the protocol WAV to a cache file (or reuse it) and return its path.

    Raises ``KeyError`` for an unknown protocol id and :class:`StreamCacheFull` when the
    cache has no room for the file.
    """
    cache = cache_dir()
    key = _key(protocol_id, duration_s, sample_rate, bit_depth, amplitude_scale)
    path = cache / f"{key}.wav"
    with _render_lock(key):
        if path.exists() and path.stat().st_size > 0:
            os.utime(path, None)  # refresh mtime so an in-use file survives pruning
            return path
        stream = protocol_template_stream(
            protocol_id,
            duration_s=duration_s,
            sample_rate=sample_rate,
            bit_depth=bit_depth,
            amplitude_scale=amplitude_scale,
        )
        with _place(cache, key, stream.content_length):
            fd, tmp_name = tempfile.mkstemp(dir=str(cache), suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as handle:
                    for chunk in stream.iter_bytes():
                        handle.write(chunk)
                os.replace(tmp_name, path)  # atomic publish
            except BaseException:
                # A failed write or render must not leave a partial file behind.
                Path(tmp_name).unlink(missing_ok=True)
                raise
        return path


def prune_cache(max_age_s: float) -> int:
    """Delete cache files older than ``max_age_s``; return how many were removed."""
    cache = cache_dir()
    now = time.time()
    removed = 0
    with _room:
        for entry in cache.glob("*.wav"):
            try:
                if now - entry.stat().st_mtime > max_age_s:
                    entry.unlink()
                    removed += 1
            except OSError:
                continue
    return removed
