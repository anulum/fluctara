# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EDF Reader
"""Dependency-free reader for European Data Format (EDF/EDF+) biosignal files.

FLUCTARA is device-agnostic software with no live hardware yet, so recorded EDF
files (e.g. the CHB-MIT scalp-EEG corpus) stand in for a live sensor: an
:class:`EdfReader` opened over a file plus :class:`fluctara.replay.stream.SignalReplay`
turns a recording into a windowed stream that drives the same DSP the closed loop
would consume live.

The reader implements the published EDF specification (Kemp & Olivan 2003) directly
so no third-party dependency (``pyedflib``/``mne``) is pulled into the runtime:

* a fixed 256-byte header, then ``n_signals`` × 256-byte per-signal headers;
* data records of little-endian 2's-complement ``int16`` samples, one contiguous
  block per signal per record;
* physical value ``= physical_min + (digital - digital_min) · gain`` where
  ``gain = (physical_max - physical_min) / (digital_max - digital_min)``.

Only 16-bit EDF is supported; 24-bit BDF (BioSemi) raises
:class:`NotImplementedError`. EDF+ annotation signals are exposed like any other
channel (their samples are ASCII TALs, not physical values) so callers can skip a
channel labelled ``"EDF Annotations"``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

import numpy as np
import numpy.typing as npt

_FIXED_HEADER_BYTES = 256
_SIGNAL_HEADER_BYTES = 256
_BYTES_PER_SAMPLE = 2


@dataclass(frozen=True)
class EdfSignalHeader:
    """Per-signal metadata parsed from an EDF header."""

    label: str
    physical_dimension: str
    physical_min: float
    physical_max: float
    digital_min: int
    digital_max: int
    samples_per_record: int
    transducer: str
    prefiltering: str

    @property
    def gain(self) -> float:
        """Physical-per-digital scale factor; ``0.0`` when the digital range is degenerate."""
        digital_range = self.digital_max - self.digital_min
        if digital_range == 0:
            return 0.0
        return (self.physical_max - self.physical_min) / digital_range


@dataclass(frozen=True)
class EdfHeader:
    """Fixed EDF header fields plus the ordered per-signal headers."""

    version: str
    patient_id: str
    recording_id: str
    start_date: str
    start_time: str
    header_bytes: int
    reserved: str
    n_records: int
    record_duration_s: float
    n_signals: int
    signals: tuple[EdfSignalHeader, ...]


def _decode_ascii(raw: bytes) -> str:
    """Decode an ASCII EDF header slice and strip padding whitespace."""
    return raw.decode("ascii", "replace").strip()


def _parse_signal_headers(path: Path, block: bytes, n_signals: int) -> tuple[EdfSignalHeader, ...]:
    """Decode and validate per-signal headers from the concatenated EDF signal block."""

    def _text(index: int, field_offset: int, width: int) -> str:
        """Extract and decode one per-signal ASCII field from the signal block."""
        return _decode_ascii(block[_seg(n_signals, index, field_offset, width)])

    signals = tuple(
        EdfSignalHeader(
            label=_text(i, 0, 16),
            transducer=_text(i, 16, 80),
            physical_dimension=_text(i, 96, 8),
            physical_min=float(_text(i, 104, 8)),
            physical_max=float(_text(i, 112, 8)),
            digital_min=int(_text(i, 120, 8)),
            digital_max=int(_text(i, 128, 8)),
            prefiltering=_text(i, 136, 80),
            samples_per_record=int(_text(i, 216, 8)),
        )
        for i in range(n_signals)
    )
    for sig in signals:
        if sig.samples_per_record <= 0:
            raise ValueError(
                f"{path}: signal {sig.label!r} declares {sig.samples_per_record} samples per record"
            )
        if not (math.isfinite(sig.physical_min) and math.isfinite(sig.physical_max)):
            raise ValueError(f"{path}: signal {sig.label!r} has non-finite physical range")
    return signals


def _parse_header(path: Path) -> EdfHeader:
    """Parse the fixed + per-signal EDF header from ``path``.

    Parameters
    ----------
    path : Path
        File to open or verify.

    Returns
    -------
    EdfHeader
        Parsed EDF recording and signal metadata.

    Raises
    ------
    ValueError
        If the file is shorter than a complete header, declares no signals,
        reports an inconsistent ``header_bytes`` length, a negative record count,
        a non-positive or non-finite record duration, a non-positive per-record
        sample count, or a non-finite physical range.
    NotImplementedError
        If the first header byte marks a 24-bit BDF file.
    """
    with path.open("rb") as handle:
        fixed = handle.read(_FIXED_HEADER_BYTES)
        if len(fixed) < _FIXED_HEADER_BYTES:
            raise ValueError(f"{path}: truncated EDF fixed header ({len(fixed)} bytes)")
        if fixed[0] == 0xFF:
            raise NotImplementedError(f"{path}: 24-bit BDF is not supported, only 16-bit EDF")

        n_signals = int(fixed[252:256])
        if n_signals <= 0:
            raise ValueError(f"{path}: EDF declares {n_signals} signals")

        block = handle.read(_SIGNAL_HEADER_BYTES * n_signals)
        if len(block) < _SIGNAL_HEADER_BYTES * n_signals:
            raise ValueError(f"{path}: truncated EDF signal headers")

    header_bytes = int(fixed[184:192])
    expected_header_bytes = _FIXED_HEADER_BYTES + _SIGNAL_HEADER_BYTES * n_signals
    if header_bytes != expected_header_bytes:
        raise ValueError(
            f"{path}: EDF header_bytes {header_bytes} != expected {expected_header_bytes}"
        )
    n_records = int(fixed[236:244])
    if n_records < 0:
        raise ValueError(f"{path}: invalid EDF record count {n_records}")
    record_duration_s = float(fixed[244:252])
    if not math.isfinite(record_duration_s) or record_duration_s <= 0.0:
        raise ValueError(f"{path}: invalid EDF record duration {record_duration_s!r}")

    signals = _parse_signal_headers(path, block, n_signals)

    return EdfHeader(
        version=_decode_ascii(fixed[0:8]),
        patient_id=_decode_ascii(fixed[8:88]),
        recording_id=_decode_ascii(fixed[88:168]),
        start_date=_decode_ascii(fixed[168:176]),
        start_time=_decode_ascii(fixed[176:184]),
        header_bytes=header_bytes,
        reserved=_decode_ascii(fixed[192:236]),
        n_records=n_records,
        record_duration_s=record_duration_s,
        n_signals=n_signals,
        signals=signals,
    )


def _seg(n_signals: int, index: int, field_offset: int, width: int) -> slice:
    """Byte slice of one per-signal field within the concatenated signal-header block.

    EDF stores each field for *all* signals contiguously (all labels, then all
    transducers, ...), so field ``k`` of signal ``index`` starts at
    ``field_offset · n_signals + index · width``.
    """
    base = field_offset * n_signals + index * width
    return slice(base, base + width)


class EdfReader:
    """Random-access reader over the signals of a single EDF/EDF+ file.

    The data section is memory-mapped as little-endian ``int16`` so only the
    windows actually read are paged in — a 42 MB, one-hour recording never has to
    be fully materialised.

    Examples
    --------
    Read eight physical samples from the packaged synthetic observation.

    >>> from importlib.resources import as_file, files
    >>> resource = files("fluctara.biometrics").joinpath("data", "synthetic_observation_v1.edf")
    >>> with as_file(resource) as path, EdfReader(path) as reader:
    ...     window = reader.read_physical(0, start=0, count=8)
    >>> window.shape
    (8,)
    """

    def __init__(self, path: str | Path) -> None:
        """Open the EDF recording, validate its header, and memory-map its sample records.

        Parameters
        ----------
        path : str | Path
            Path to the ``.edf`` file.
        """
        self._path = Path(path)
        self._header = _parse_header(self._path)
        samples = [signal.samples_per_record for signal in self._header.signals]
        self._record_sample_count = sum(samples)
        offsets: list[int] = []
        running = 0
        for count in samples:
            offsets.append(running)
            running += count
        self._signal_offsets = tuple(offsets)
        self._data: npt.NDArray[np.int16] = np.memmap(
            self._path,
            dtype="<i2",
            mode="r",
            offset=self._header.header_bytes,
            shape=(self._record_sample_count * self._header.n_records,),
        )

    @property
    def header(self) -> EdfHeader:
        """The parsed EDF header."""
        return self._header

    @property
    def n_signals(self) -> int:
        """Number of signals (channels) in the file."""
        return self._header.n_signals

    @property
    def signal_labels(self) -> tuple[str, ...]:
        """Ordered channel labels (e.g. ``("FP1-F7", "F7-T7", ...)``)."""
        return tuple(signal.label for signal in self._header.signals)

    def _validate_signal(self, signal: int) -> EdfSignalHeader:
        """Return metadata for ``signal`` after checking ``0 <= signal < n_signals``."""
        if isinstance(signal, bool) or signal < 0 or signal >= self._header.n_signals:
            raise ValueError(
                f"signal index {signal!r} out of range for {self._header.n_signals} signals"
            )
        return self._header.signals[signal]

    def sample_rate(self, signal: int) -> float:
        """Return ``signal`` rate in Hz (``samples_per_record / record_duration``)."""
        header = self._validate_signal(signal)
        return header.samples_per_record / self._header.record_duration_s

    def n_samples(self, signal: int) -> int:
        """Total number of samples available for ``signal``."""
        header = self._validate_signal(signal)
        return header.samples_per_record * self._header.n_records

    def read_physical(
        self, signal: int, start: int = 0, count: int | None = None
    ) -> npt.NDArray[np.float64]:
        """Read a window of ``signal`` in physical units (e.g. µV).

        Parameters
        ----------
        signal : int
            Channel index in ``[0, n_signals)``.
        start : int
            First sample offset within the channel.
        count : int | None
            Number of samples; ``None`` reads to the end of the channel.

        Returns
        -------
        npt.NDArray[np.float64]
            ``float64`` physical values, length ``count``.

        Notes
        -----
        ``ValueError`` — If ``signal`` is invalid, window bounds are booleans, or the
        requested window falls outside the channel.
        """
        count = self._resolve_window(signal, start, count)
        if count == 0:
            return np.empty(0, dtype=np.float64)
        header = self._header.signals[signal]
        digital = self._gather_digital(signal, start, count).astype(np.float64)
        return header.physical_min + (digital - header.digital_min) * header.gain

    def read_digital(
        self, signal: int, start: int = 0, count: int | None = None
    ) -> npt.NDArray[np.int16]:
        """Read a window of ``signal`` as raw (unscaled) digital samples.

        Used for the EDF+ ``"EDF Annotations"`` channel, whose int16 samples carry the
        raw bytes of the time-stamped annotation list rather than physical values.
        """
        count = self._resolve_window(signal, start, count)
        if count == 0:
            return np.empty(0, dtype=np.int16)
        return self._gather_digital(signal, start, count)

    def _resolve_window(self, signal: int, start: int, count: int | None) -> int:
        """Validate ``signal`` and ``(start, count)`` and return the resolved window length."""
        total = self.n_samples(signal)
        if isinstance(start, bool) or (count is not None and isinstance(count, bool)):
            raise ValueError("window bounds must be integers, not booleans")
        if count is None:
            count = total - start
        if start < 0 or count < 0 or start + count > total:
            raise ValueError(
                f"window [{start}, {start + count}) out of range for signal {signal} "
                f"of length {total}"
            )
        return count

    def _gather_digital(self, signal: int, start: int, count: int) -> npt.NDArray[np.int16]:
        """Collect ``count`` contiguous ``int16`` samples for ``signal`` across EDF records."""
        per_record = self._header.signals[signal].samples_per_record
        first_record = start // per_record
        last_record = (start + count - 1) // per_record
        records = np.arange(first_record, last_record + 1)
        within = np.arange(per_record)
        flat = (
            records[:, None] * self._record_sample_count
            + self._signal_offsets[signal]
            + within[None, :]
        ).ravel()
        local_start = start - first_record * per_record
        return np.asarray(self._data[flat][local_start : local_start + count], dtype=np.int16)

    def close(self) -> None:
        """Release the memory map."""
        data = getattr(self, "_data", None)
        if data is not None:
            del self._data

    def __enter__(self) -> EdfReader:
        """Return ``self`` on context-manager entry."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Release the memory map on context-manager exit."""
        self.close()
