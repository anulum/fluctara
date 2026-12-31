# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Readings without a frame
"""Check the readings of a packet that a client sends without a frame contract.

A :class:`~fluctara.contracts.frames.SignalFrame` limits its channels and samples itself. The
older ``data`` object of a tick or an ingest does not, and the closed loop keeps a buffer for
every channel it is given. So its size and its numbers are checked before anything keeps them.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import Any

from fluctara.contracts.frames import MAX_CHANNELS
from fluctara.refusals import RequestRefusal

MAX_CHANNEL_SAMPLES = 65_536
"""Samples of one channel in a packet: 16 s at the highest EEG rate."""
MAX_BEATS = 4_096
"""Heart intervals in a packet; the analysis keeps fewer."""
MAX_GLUCOSE_READINGS = 4_096
"""Glucose readings in a packet: two weeks of a sensor that reads every five minutes."""


class RawPacketRejected(RequestRefusal):
    """A packet holds more than the closed loop takes, or a reading that is no number."""


def _is_reading(value: object) -> bool:
    """Return whether ``value`` is a finite number that a float can hold."""
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and abs(value) <= sys.float_info.max
    )


def _numbers(values: object, most: int) -> bool:
    """Return whether ``values`` is a list of at most ``most`` readings."""
    return isinstance(values, list) and len(values) <= most and all(map(_is_reading, values))


def refuse_unusable_packet(data: Mapping[str, Any]) -> None:
    """Refuse a packet whose readings cannot be kept safely.

    Parameters
    ----------
    data : Mapping[str, Any]
        Readings of a tick or an ingest: ``<kind>_channels`` as lists of samples,
        ``rr_intervals_ms``, ``hr_rr_ms`` and the number of ``cgm_readings``. Other fields,
        and the glucose values, are left to their readers.

    Raises
    ------
    RawPacketRejected
        A field has too many channels or samples, or a reading is no finite number. The
        message names the field and never the value.
    """
    for name, rows in data.items():
        if not name.endswith("_channels") or rows is None:
            continue
        usable = isinstance(rows, list) and len(rows) <= MAX_CHANNELS
        if not usable or not all(_numbers(row, MAX_CHANNEL_SAMPLES) for row in rows):
            raise RawPacketRejected(
                f"{name[:40]} must be a list of at most {MAX_CHANNELS} channels, "
                f"each with at most {MAX_CHANNEL_SAMPLES} finite numbers"
            )
    beats = data.get("rr_intervals_ms")
    if beats is not None and not _numbers(beats, MAX_BEATS):
        raise RawPacketRejected(
            f"rr_intervals_ms must be a list of at most {MAX_BEATS} finite numbers"
        )
    beat = data.get("hr_rr_ms")
    if beat is not None and not _is_reading(beat):
        raise RawPacketRejected("hr_rr_ms must be a finite number")
    glucose = data.get("cgm_readings")
    if isinstance(glucose, list) and len(glucose) > MAX_GLUCOSE_READINGS:
        raise RawPacketRejected(f"cgm_readings holds at most {MAX_GLUCOSE_READINGS} readings")
