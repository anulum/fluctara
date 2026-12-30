# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow preset timing
"""Keep source timing independent for each BrainFlow preset and session."""

from __future__ import annotations

import math
from collections.abc import Sequence

from fluctara.contracts.frames import QualityAnnotation, QualitySeverity


class PresetClock:
    """Compare successive sample times and measure drift from the first valid block."""

    def __init__(self) -> None:
        """Start without a previous sample or a source-to-host offset."""
        self._last_s: float | None = None
        self._initial_offset_ns: int | None = None

    def measure(
        self, times: Sequence[float], channel: int, arrival_ns: int
    ) -> tuple[dict[str, int], list[QualityAnnotation]]:
        """Check the entire clock row before advancing the preset.

        Parameters
        ----------
        times : Sequence[float]
            Source seconds in sample order for this nonempty block.
        channel : int
            Index of the timestamp row in the board descriptor.
        arrival_ns : int
            Monotonic time of receipt on the host, in nanoseconds.

        Returns
        -------
        tuple[dict[str, int], list[QualityAnnotation]]
            Timing fields and at most one warning. Invalid samples prevent
            the block from setting a baseline or replacing a valid reading.
        """
        previous = times[0]
        backwards = False
        for current in times:
            if not 0.0 <= current * 1_000_000_000 < math.inf:
                return {}, [
                    QualityAnnotation(
                        code="source_timestamp_invalid",
                        severity=QualitySeverity.WARNING,
                        detail=(
                            "BrainFlow timestamp exceeds the nanosecond conversion range"
                            if 0.0 <= current < math.inf
                            else "BrainFlow timestamp channel contained a non-finite "
                            "or negative value"
                        ),
                    )
                ]
            if current < previous:
                backwards = True
            previous = current

        quality: list[QualityAnnotation] = []
        crossed = self._last_s is not None and times[0] < self._last_s
        if crossed or backwards:
            quality.append(
                QualityAnnotation(
                    code="source_timestamp_non_monotonic",
                    severity=QualitySeverity.WARNING,
                    detail=(
                        "BrainFlow hardware timestamp regressed relative to previous frame"
                        if crossed
                        else "BrainFlow hardware timestamp regressed within the frame"
                    ),
                )
            )
        last_ns = round(times[-1] * 1_000_000_000)
        offset_ns = last_ns - arrival_ns
        if self._initial_offset_ns is None:
            self._initial_offset_ns = offset_ns
        self._last_s = times[-1]
        return (
            {
                "source_timestamp_ns": last_ns,
                "source_timestamp_first_ns": round(times[0] * 1_000_000_000),
                "arrival_monotonic_ns": arrival_ns,
                "clock_drift_ns": offset_ns - self._initial_offset_ns,
                "timestamp_channel_index": channel,
            },
            quality,
        )
