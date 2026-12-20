# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WFDB Reader
"""Dependency-free reader for PhysioNet WFDB records (``.hea`` + ``.dat``).

The MIT-BIH corpora (e.g. the Atrial Fibrillation Database used to exercise the HRV
pipeline offline) ship as WFDB, not EDF. This reads the two formats those records
use — **212** (two 12-bit samples packed into three bytes) and **16** (little-endian
``int16``) — directly, so no ``wfdb``/``pyedflib`` runtime dependency is added.

Physical value ``= (raw - adc_zero) / gain`` where ``gain`` is in ADC units per
physical unit (WFDB's default 200 adu/mV is used when the header records ``0``).
Decoding is verified against the per-signal checksum stored in the header.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

import numpy as np
import numpy.typing as npt

_DEFAULT_GAIN = 200.0
_TWELVE_BIT_SIGN = 2048
_TWELVE_BIT_SPAN = 4096


@dataclass(frozen=True)
class WfdbSignal:
    """Per-signal metadata from a WFDB header line."""

    file_name: str
    fmt: int
    gain: float
    adc_zero: int
    initial_value: int
    checksum: int
    label: str


@dataclass(frozen=True)
class WfdbHeader:
    """Parsed WFDB header (record line + per-signal lines)."""

    record_name: str
    n_signals: int
    sample_rate: float
    n_samples: int
    signals: tuple[WfdbSignal, ...]


def _parse_header(path: Path) -> WfdbHeader:
    """Parse a ``.hea`` header, skipping comment (``#``) and blank lines."""
    lines = [
        stripped
        for line in path.read_text(encoding="ascii").splitlines()
        if (stripped := line.strip()) and not stripped.startswith("#")
    ]
    if not lines:
        raise ValueError(f"{path}: empty WFDB header")
    record = lines[0].split()
    if len(record) < 2:
        raise ValueError(f"{path}: malformed WFDB record line")
    n_signals = int(record[1])
    if n_signals <= 0:
        raise ValueError(f"{path}: WFDB header declares {n_signals} signals")
    sample_rate = float(record[2].split("/")[0]) if len(record) > 2 else 250.0
    if not math.isfinite(sample_rate) or sample_rate <= 0.0:
        raise ValueError(f"{path}: invalid WFDB sample rate {sample_rate!r}")
    n_samples = int(record[3]) if len(record) > 3 else 0
    if n_samples < 0:
        raise ValueError(f"{path}: invalid WFDB sample count {n_samples}")
    if len(lines) < 1 + n_signals:
        raise ValueError(f"{path}: header declares {n_signals} signals but has fewer lines")

    signals = tuple(_parse_signal_line(lines[1 + i]) for i in range(n_signals))
    return WfdbHeader(record[0], n_signals, sample_rate, n_samples, signals)


def _parse_signal_line(line: str) -> WfdbSignal:
    """Parse one WFDB signal-specification line into :class:`WfdbSignal`."""
    fields = line.split()
    if len(fields) < 2:
        raise ValueError(f"malformed WFDB signal line: {line!r}")
    fmt_match = re.match(r"\d+", fields[1])
    if fmt_match is None:
        raise ValueError(f"unparseable WFDB signal format: {fields[1]!r}")
    fmt = int(fmt_match.group())
    gain = float(fields[2].split("/")[0].split("(")[0]) if len(fields) > 2 else 0.0
    if gain == 0.0:
        gain = _DEFAULT_GAIN
    if not math.isfinite(gain) or gain < 0.0:
        raise ValueError(f"invalid WFDB signal gain: {gain!r}")
    adc_zero = int(fields[4]) if len(fields) > 4 else 0
    initial_value = int(fields[5]) if len(fields) > 5 else 0
    checksum = int(fields[6]) if len(fields) > 6 else 0
    label = " ".join(fields[8:]) if len(fields) > 8 else fields[0]
    return WfdbSignal(fields[0], fmt, gain, adc_zero, initial_value, checksum, label)


def _decode_212(raw: npt.NDArray[np.uint8]) -> npt.NDArray[np.int32]:
    """Decode format-212 bytes (two 12-bit samples per three bytes) to signed int32."""
    triples = raw[: (raw.size // 3) * 3].reshape(-1, 3).astype(np.int32)
    first = ((triples[:, 1] & 0x0F) << 8) | triples[:, 0]
    second = ((triples[:, 1] & 0xF0) << 4) | triples[:, 2]
    first[first >= _TWELVE_BIT_SIGN] -= _TWELVE_BIT_SPAN
    second[second >= _TWELVE_BIT_SIGN] -= _TWELVE_BIT_SPAN
    values = np.empty(triples.shape[0] * 2, dtype=np.int32)
    values[0::2] = first
    values[1::2] = second
    return values


class WfdbReader:
    """Random-access reader over a single-``.dat`` WFDB record.

    Assumes all signals share one ``.dat`` file and one format (the MIT-BIH layout).
    """

    def __init__(self, header_path: str | Path) -> None:
        """Open the WFDB header and validate single-file format 16 or 212."""
        self._path = Path(header_path)
        self._header = _parse_header(self._path)
        file_names = {signal.file_name for signal in self._header.signals}
        if len(file_names) != 1:
            raise NotImplementedError("multi-file WFDB records are not supported")
        formats = {signal.fmt for signal in self._header.signals}
        if len(formats) != 1:
            raise NotImplementedError("mixed WFDB signal formats are not supported")
        self._fmt = formats.pop()
        if self._fmt not in (16, 212):
            raise NotImplementedError(f"WFDB format {self._fmt} is not supported (only 16 and 212)")
        self._dat = self._path.with_name(self._header.signals[0].file_name)

    @property
    def header(self) -> WfdbHeader:
        """The parsed WFDB header."""
        return self._header

    @property
    def n_signals(self) -> int:
        """Number of signals in the record."""
        return self._header.n_signals

    @property
    def signal_labels(self) -> tuple[str, ...]:
        """Ordered signal labels."""
        return tuple(signal.label for signal in self._header.signals)

    def _validate_signal(self, signal: int) -> WfdbSignal:
        """Return metadata for ``signal`` after checking ``0 <= signal < n_signals``."""
        if isinstance(signal, bool) or signal < 0 or signal >= self._header.n_signals:
            raise ValueError(
                f"signal index {signal!r} out of range for {self._header.n_signals} signals"
            )
        return self._header.signals[signal]

    def sample_rate(self, signal: int = 0) -> float:
        """Return sampling rate in hertz (shared across signals)."""
        self._validate_signal(signal)
        return self._header.sample_rate

    def n_samples(self, signal: int = 0) -> int:
        """Return number of samples (frames) per signal."""
        self._validate_signal(signal)
        return self._header.n_samples

    def _read_digital(self, signal: int, start: int, count: int) -> npt.NDArray[np.int32]:
        """Decode ``count`` raw ADC samples starting at frame ``start`` for ``signal``."""
        n_signals = self._header.n_signals
        first_sample = start * n_signals
        last_sample = (start + count) * n_signals
        if self._fmt == 212:
            pair_lo = first_sample // 2
            pair_hi = (last_sample - 1) // 2
            raw = np.fromfile(
                self._dat, dtype=np.uint8, count=(pair_hi - pair_lo + 1) * 3, offset=pair_lo * 3
            )
            base = pair_lo * 2
            interleaved = _decode_212(raw)[first_sample - base : last_sample - base]
        else:  # format 16 (the only other value allowed by __init__)
            block = np.fromfile(
                self._dat, dtype="<i2", count=last_sample - first_sample, offset=first_sample * 2
            )
            interleaved = block.astype(np.int32)
        expected = last_sample - first_sample
        if interleaved.size < expected:
            raise ValueError(
                f"{self._dat}: truncated WFDB data (expected {expected} samples, "
                f"got {interleaved.size})"
            )
        return interleaved[signal::n_signals]

    def read_physical(
        self, signal: int, start: int = 0, count: int | None = None
    ) -> npt.NDArray[np.float64]:
        """Read a window of ``signal`` in physical units (mV).

        Parameters
        ----------
        signal : int
            Signal whose samples are being analysed or read.
        start : int
            Offset of the first sample to read.
        count : int | None
            Number of physical samples to read.

        Returns
        -------
        npt.NDArray[np.float64]
            Calibrated samples in the requested interval.

        Raises
        ------
        ValueError
            If ``signal`` is invalid, window bounds are booleans, the requested
            window falls outside the record, or the ``.dat`` file is truncated.
        """
        header = self._validate_signal(signal)
        if isinstance(start, bool) or (count is not None and isinstance(count, bool)):
            raise ValueError("window bounds must be integers, not booleans")
        total = self._header.n_samples
        if count is None:
            count = total - start
        if start < 0 or count < 0 or start + count > total:
            raise ValueError(f"window [{start}, {start + count}) out of range for length {total}")
        if count == 0:
            return np.empty(0, dtype=np.float64)
        digital = self._read_digital(signal, start, count).astype(np.float64)
        return (digital - header.adc_zero) / header.gain

    def verify_checksum(self, signal: int) -> bool:
        """Whether the decoded signal's 16-bit sum matches the header checksum."""
        header = self._validate_signal(signal)
        total = self._header.n_samples
        if total == 0:
            return header.checksum == 0
        digital = self._read_digital(signal, 0, total)
        computed = int(np.sum(digital).astype(np.int16))
        return computed == header.checksum

    def close(self) -> None:
        """No-op; reads are stateless (kept for API parity with :class:`EdfReader`)."""

    def __enter__(self) -> WfdbReader:
        """Return ``self`` on context-manager entry."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the reader on context-manager exit."""
        self.close()
