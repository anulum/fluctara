# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Preserve BrainFlow file markers
"""Recover recorded events that the playback board replaces with its own queue."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np

# BrainFlow 5.24.0 playback_file_board.cpp:22,276,303-325. fgets reserves
# one byte for the terminator and the native parser skips wrong-width lines.
_NATIVE_LINE_BUFFER = 8192


def _read_sample(source: BinaryIO, width: int) -> list[float] | None:
    """Parse a single native TSV or CSV sample, distinguishing clean EOF from a bad row."""
    line = source.readline(_NATIVE_LINE_BUFFER)
    if not line:
        return None
    if len(line) == _NATIVE_LINE_BUFFER:
        raise OSError("BrainFlow recording row exceeds the native line limit")
    fields = line.rstrip(b"\r\n").split(b"\t" if b"\t" in line else b",")
    if len(fields) != width:
        raise OSError("BrainFlow playback row width changed")
    try:
        return [float(field) for field in fields]
    except ValueError as exc:
        raise OSError("Invalid numeric field in BrainFlow recording") from exc


class PlaybackMarkers:
    """Read one sample at a time from each preset alongside the native playback board.

    The recording must remain unchanged throughout replay. Native playback uses
    old_timestamps so a skipped row or dropped block can be detected before
    attaching events. Keep the current block and at most one pending row per preset.
    """

    def __init__(self, stack: ExitStack) -> None:
        """Close all preset readers when the polling worker exits."""
        self._stack = stack
        self._files: dict[int, BinaryIO] = {}
        self._pending: dict[int, list[float] | None] = {}

    def restore(self, preset: int, path: Path, marker: int, data: Any) -> None:
        """Restore a block in place only when all non-marker rows match the file.

        Parameters
        ----------
        preset : int
            BrainFlow preset whose reader tracks the current file position.
        path : Path
            Original recording for this preset.
        marker : int
            Row index of the events to restore from the recording.
        data : Any
            Writable native block with channels in rows and samples in columns.

        Raises
        ------
        OSError
            The source is unreadable or the native samples no longer align.
        """
        if preset not in self._files:
            self._files[preset] = self._stack.enter_context(path.open("rb"))
        source = self._files[preset]
        width, count = data.shape
        if not count:
            # At EOF the native player keeps polling. Inspect the next file row
            # once, retaining it through any gap until the native sample arrives.
            if preset not in self._pending:
                self._pending[preset] = _read_sample(source, width)
            return
        original = np.empty_like(data)
        for column in range(count):
            sample = (
                self._pending.pop(preset)
                if preset in self._pending
                else _read_sample(source, width)
            )
            if sample is None:
                raise OSError("BrainFlow recording ended before the native block")
            original[:, column] = sample
        # board.cpp:170-179 replaces this one row even with an empty marker queue.
        events = original[marker].copy()
        original[marker] = data[marker]
        if not np.array_equal(original, data, equal_nan=True):
            raise OSError("BrainFlow playback samples no longer match the recording")
        data[marker] = events
