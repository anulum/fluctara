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


class PlaybackMarkers:
    """Read one sample at a time from each preset alongside the native playback board.

    The recording must remain unchanged throughout replay. Native playback uses
    old_timestamps so a skipped row or dropped block can be detected before
    attaching events. Keep only the current block in memory.
    """

    def __init__(self, stack: ExitStack) -> None:
        """Close all preset readers when the polling worker exits."""
        self._stack = stack
        self._files: dict[int, BinaryIO] = {}

    def restore(self, preset: int, path: Path, marker: int, data: Any) -> None:
        """Restore a block in place only when all non-marker rows match the file.

        Raises
        ------
        OSError
            The source is unreadable or the native samples no longer align.
        """
        if preset not in self._files:
            self._files[preset] = self._stack.enter_context(path.open("rb"))
        source = self._files[preset]
        original = np.empty_like(data)
        for column in range(data.shape[1]):
            # BrainFlow 5.24.0 playback_file_board.cpp:303-325 accepts TSV and CSV.
            line = source.readline(1 << 20).rstrip(b"\r\n")
            fields = line.split(b"\t" if b"\t" in line else b",")
            if len(fields) != data.shape[0]:
                raise OSError("BrainFlow playback row width changed or recording ended early")
            try:
                original[:, column] = [float(field) for field in fields]
            except ValueError as exc:
                raise OSError("Invalid numeric field in BrainFlow recording") from exc
        # board.cpp:170-179 replaces this one row even with an empty marker queue.
        events = original[marker].copy()
        original[marker] = data[marker]
        if not np.array_equal(original, data, equal_nan=True):
            raise OSError("BrainFlow playback samples no longer match the recording")
        data[marker] = events
