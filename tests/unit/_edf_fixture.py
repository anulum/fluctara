# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EDF Test Fixture Builder
"""Spec-compliant synthetic EDF writer shared by the replay unit tests.

Underscore-prefixed so pytest does not collect it as a test module. Keeps every
replay test hermetic — no dependency on the multi-megabyte real corpus.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

PHYS = (-100.0, 100.0)
DIG = (-2048, 2047)


def digitise(values: np.ndarray) -> np.ndarray:
    """Quantise physical values to int16 the way an EDF acquisition would."""
    pmin, pmax = PHYS
    dmin, dmax = DIG
    gain = (pmax - pmin) / (dmax - dmin)
    digital = np.round((values - pmin) / gain + dmin)
    samples: np.ndarray = np.clip(digital, dmin, dmax).astype("<i2")
    return samples


def write_edf(
    path: Path,
    channels: list[np.ndarray],
    samples_per_record: list[int],
    n_records: int,
    *,
    record_duration: float = 1.0,
    labels: list[str] | None = None,
    version: str = "0",
    reserved: str = "",
) -> Path:
    """Assemble a spec-compliant EDF file from per-channel physical signals."""
    n_signals = len(channels)
    labels = labels or [f"CH{i}" for i in range(n_signals)]
    pmin, pmax = PHYS
    dmin, dmax = DIG

    def field(value: object, width: int) -> bytes:
        return str(value).ljust(width)[:width].encode("ascii")

    def group(values: list[object], width: int) -> bytes:
        return b"".join(field(v, width) for v in values)

    fixed = (
        field(version, 8)
        + field("patient", 80)
        + field("recording", 80)
        + field("01.01.24", 8)
        + field("00.00.00", 8)
        + field(256 * (n_signals + 1), 8)
        + field(reserved, 44)
        + field(n_records, 8)
        + field(record_duration, 8)
        + field(n_signals, 4)
    )
    assert len(fixed) == 256

    signal_block = (
        group(list(labels), 16)
        + group(["AgAgCl"] * n_signals, 80)
        + group(["uV"] * n_signals, 8)
        + group([pmin] * n_signals, 8)
        + group([pmax] * n_signals, 8)
        + group([dmin] * n_signals, 8)
        + group([dmax] * n_signals, 8)
        + group([""] * n_signals, 80)
        + group(list(samples_per_record), 8)
        + group([""] * n_signals, 32)
    )
    assert len(signal_block) == 256 * n_signals

    digital = [digitise(channel) for channel in channels]
    data = bytearray()
    for record in range(n_records):
        for j in range(n_signals):
            spr = samples_per_record[j]
            data += digital[j][record * spr : (record + 1) * spr].tobytes()

    path.write_bytes(fixed + signal_block + bytes(data))
    return path
