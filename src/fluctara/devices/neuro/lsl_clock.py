# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL inlet clock synchronisation
"""Measure the correspondence between remote LSL time and the host monotonic clock."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_runtime import CLOCK_TIMEOUT_ERRORS

#: Seconds between periodic clock probes.
DEFAULT_TIME_CORRECTION_INTERVAL_S = 5.0
#: Seconds allowed for the initial clock handshake.
DEFAULT_TIME_CORRECTION_TIMEOUT_S = 2.0
#: Minimum uncertainty for a synchronised source, one millisecond.
MIN_CLOCK_UNCERTAINTY_NS = 1_000_000
# The recording header uses a signed 64-bit nanosecond count.
_MAX_RECORDED_UNCERTAINTY_NS = 2**63 - 1


def _reading(value: object) -> float | None:
    """Accept finite clock readings while excluding boolean status flags."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        reading = float(value)
    except OverflowError:
        return None
    return reading if math.isfinite(reading) else None


class LslInletClock:
    """Retain a single immutable clock estimate for the current inlet session."""

    def __init__(self, interval_s: float = DEFAULT_TIME_CORRECTION_INTERVAL_S) -> None:
        """Configure the minimum interval between clock probes.

        Parameters
        ----------
        interval_s : float
            Seconds between probes on the same inlet.

        Raises
        ------
        ValueError
            If the interval is non-positive or non-finite.
        """
        if not (math.isfinite(interval_s) and interval_s > 0):
            raise ValueError(
                "time_correction_interval_s must be a positive, finite number of seconds"
            )
        self._interval_s = interval_s
        self._last_probe = 0.0
        self._local_clock: Callable[[], object] | None = None
        self._snapshot: LslChunkClockState | None = None

    @property
    def snapshot(self) -> LslChunkClockState | None:
        """Return the most recent measurement, shared by the packet and its frame."""
        return self._snapshot

    def start(self, inlet: object, driver: object) -> None:
        """Forget the previous session before trying the new inlet's first measurement."""
        self._snapshot = None
        self._local_clock = getattr(driver, "local_clock", None)
        self._probe(inlet, DEFAULT_TIME_CORRECTION_TIMEOUT_S)

    def refresh_if_due(self, inlet: object, *, timeout_s: float) -> None:
        """Refresh on the inlet's poll thread without probing on every sample."""
        if time.monotonic() - self._last_probe >= self._interval_s:
            self._probe(inlet, timeout_s)

    def _probe(self, inlet: object, timeout_s: float) -> None:
        """Bracket the local clock call alone, excluding network handshake time."""
        self._last_probe = time.monotonic()
        correction = getattr(inlet, "time_correction", None)
        local_clock = self._local_clock
        if not callable(correction) or not callable(local_clock):
            return
        try:
            offset_s = correction(timeout=timeout_s)
        except CLOCK_TIMEOUT_ERRORS:
            return
        before_ns = time.monotonic_ns()
        local_s = local_clock()
        after_ns = time.monotonic_ns()
        self.observe(offset_s, local_s, before_ns=before_ns, after_ns=after_ns)

    def observe(self, offset_s: object, local_s: object, *, before_ns: int, after_ns: int) -> None:
        """Pair a measured correction with a local clock reading and its host time bounds.

        A failed reading keeps the last good estimate. A measured clock step that
        cannot fit a recording invalidates the old estimate. The next measurement
        can then establish a fresh anchor without carrying over that step.
        """
        offset, local = _reading(offset_s), _reading(local_s)
        if offset is None or local is None or after_ns < before_ns:
            return
        previous = self._snapshot
        step_ns = 0.0 if previous is None else abs(offset - previous.offset_s) * 1e9
        if not math.isfinite(step_ns):
            self._snapshot = None
            return
        bracket_ns = (after_ns - before_ns) // 2
        uncertainty_ns = MIN_CLOCK_UNCERTAINTY_NS + bracket_ns + round(step_ns)
        if uncertainty_ns > _MAX_RECORDED_UNCERTAINTY_NS:
            self._snapshot = None
            return
        self._snapshot = LslChunkClockState(
            offset_s=offset,
            anchor_lsl_s=local,
            anchor_mono_ns=(before_ns + after_ns) // 2,
            uncertainty_ns=uncertainty_ns,
        )
