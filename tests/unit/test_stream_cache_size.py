# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Size of the stream cache
"""All rendered streams together stay within a size."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from fluctara.protocols.stream_cache import (
    DEFAULT_CACHE_BYTES,
    IN_USE_S,
    StreamCacheFull,
    cache_limit,
    prune_cache,
    render_to_cache,
)

SETTINGS = ("FLUCTARA_STREAM_CACHE_DIR", "FLUCTARA_STREAM_CACHE_MAX_BYTES")


def _render(amplitude: float) -> Path:
    return render_to_cache(
        "power_nap", duration_s=0.1, sample_rate=8000, bit_depth=16, amplitude_scale=amplitude
    )


@pytest.fixture
def room_for(tmp_path: Path) -> Iterator[Callable[[int], int]]:
    """Set the limit to a number of files and return the size of one."""
    before = {name: os.environ.get(name) for name in SETTINGS}
    os.environ["FLUCTARA_STREAM_CACHE_DIR"] = str(tmp_path)
    size = _render(0.0).stat().st_size
    (path,) = tmp_path.iterdir()
    path.unlink()

    def limit(files: int) -> int:
        os.environ["FLUCTARA_STREAM_CACHE_MAX_BYTES"] = str(files * size)
        return size

    try:
        yield limit
    finally:
        for name, value in before.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value


def _asked_for(path: Path, seconds_ago: float) -> None:
    then = time.time() - seconds_ago
    os.utime(path, (then, then))


def test_the_file_unused_longest_makes_room(tmp_path: Path, room_for: Callable[[int], int]) -> None:
    """The third file replaces the one that nobody asked for longest."""
    room_for(2)
    first, second = _render(0.1), _render(0.2)
    _asked_for(first, 10 * IN_USE_S)
    _asked_for(second, 20 * IN_USE_S)
    third = _render(0.3)
    assert sorted(tmp_path.iterdir()) == sorted([first, third])
    # A cached file is served again without looking for room.
    assert _render(0.1) == first


def test_files_in_use_are_not_deleted(tmp_path: Path, room_for: Callable[[int], int]) -> None:
    """When every file was asked for just now, a new stream is refused and nothing changes."""
    room_for(2)
    kept = {_render(0.1), _render(0.2)}
    with pytest.raises(StreamCacheFull, match="no room for another stream"):
        _render(0.3)
    assert set(tmp_path.iterdir()) == kept
    # A refused render leaves its place free: after a deletion the next one fits.
    kept.pop().unlink()
    assert _render(0.3).exists()


def test_a_file_larger_than_the_cache_is_refused_and_deletes_nothing(
    tmp_path: Path, room_for: Callable[[int], int]
) -> None:
    """Old files stay when even all of them together would not make room."""
    room_for(1)
    old = _render(0.1)
    _asked_for(old, 10 * IN_USE_S)
    with pytest.raises(StreamCacheFull):
        render_to_cache(
            "power_nap", duration_s=0.5, sample_rate=8000, bit_depth=16, amplitude_scale=0.2
        )
    assert list(tmp_path.iterdir()) == [old]


def test_a_file_that_is_gone_already_takes_no_room(
    tmp_path: Path, room_for: Callable[[int], int]
) -> None:
    """A name without a file behind it is what another process leaves for a moment."""
    room_for(1)
    (tmp_path / "gone.wav").symlink_to(tmp_path / "deleted by another process")
    assert _render(0.1).exists()


def test_the_limit_is_eight_gibibytes_unless_the_settings_name_one(
    room_for: Callable[[int], int],
) -> None:
    """An empty setting counts as none."""
    size = room_for(3)
    assert cache_limit() == 3 * size
    for unset in ("", " "):
        os.environ["FLUCTARA_STREAM_CACHE_MAX_BYTES"] = unset
        assert cache_limit() == DEFAULT_CACHE_BYTES == 8 * 1024**3
    assert prune_cache(max_age_s=0.0) == 0
