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
same file; stale files are pruned by age.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Literal

from fluctara.protocols.templates import protocol_template_stream

_locks_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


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

    Raises ``KeyError`` for an unknown protocol id.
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
    for entry in cache.glob("*.wav"):
        try:
            if now - entry.stat().st_mtime > max_age_s:
                entry.unlink()
                removed += 1
        except OSError:
            continue
    return removed
