# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WFDB Test Fixture Builder
"""Spec-compliant synthetic WFDB writer (formats 16 and 212) for the replay tests.

Underscore-prefixed so pytest does not collect it. Keeps the WFDB reader/HRV tests
hermetic — no dependency on the real MIT-BIH corpus.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


def _encode_16(interleaved: np.ndarray) -> bytes:
    return interleaved.astype("<i2").tobytes()


def _encode_212(interleaved: np.ndarray) -> bytes:
    values = interleaved.astype(np.int32)
    if values.size % 2:
        values = np.append(values, np.int32(0))
    first = values[0::2] & 0xFFF
    second = values[1::2] & 0xFFF
    out = np.empty(first.size * 3, dtype=np.uint8)
    out[0::3] = first & 0xFF
    out[1::3] = ((second >> 4) & 0xF0) | ((first >> 8) & 0x0F)
    out[2::3] = second & 0xFF
    return out.tobytes()


def write_wfdb(
    header_path: Path,
    channels: list[np.ndarray],
    *,
    fmt: int = 16,
    sample_rate: float = 250.0,
    gain: float = 200.0,
    adc_zero: int = 0,
    labels: list[str] | None = None,
    record_name: str | None = None,
) -> Path:
    """Write a synthetic single-``.dat`` WFDB record from per-channel digital values."""
    n_signals = len(channels)
    n_samples = len(channels[0])
    record_name = record_name or header_path.stem
    labels = labels or [f"ECG{i}" for i in range(n_signals)]
    dat_name = f"{record_name}.dat"

    interleaved = np.empty(n_samples * n_signals, dtype=np.int32)
    for i, channel in enumerate(channels):
        interleaved[i::n_signals] = channel
    data = _encode_212(interleaved) if fmt == 212 else _encode_16(interleaved)
    header_path.with_name(dat_name).write_bytes(data)

    lines = [f"{record_name} {n_signals} {sample_rate:g} {n_samples}"]
    for i, channel in enumerate(channels):
        checksum = int(np.sum(channel).astype(np.int16))
        initial = int(channel[0])
        lines.append(f"{dat_name} {fmt} {gain:g} 12 {adc_zero} {initial} {checksum} 0 {labels[i]}")
    header_path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return header_path
