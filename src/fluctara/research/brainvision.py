# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainVision Core Data Format 1.0 codec
"""Write and read BrainVision Core Data Format 1.0 EEG recordings.

A recording is three files: the ``.vhdr`` header, the ``.vmrk`` marker file and the
``.eeg`` binary payload of little-endian multiplexed ``IEEE_FLOAT_32`` microvolt values.
This is the primary-recording format of the BIDS-EEG v1.9.0 export.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Sequence
from pathlib import Path

from fluctara.research.bids_model import BidsChannelSpec, BidsEventRecord


def _encode_label(value: str, *, allow_comma: bool = True) -> str:
    """Encode commas in channel names and marker descriptions without losing literal text."""
    if not value.isprintable() or r"\1" in value or (not allow_comma and "," in value):
        raise ValueError("BrainVision cannot represent this label unambiguously.")
    return value.replace(",", r"\1")


def _positive_rate(value: float) -> float:
    """Return the sampling rate as a float, refused unless positive and finite."""
    try:
        rate = float(value)
    except OverflowError as exc:
        raise ValueError("sampling_frequency_hz exceeds the numeric range.") from exc
    if not math.isfinite(rate) or rate <= 0:
        raise ValueError("sampling_frequency_hz must be positive and finite.")
    return rate


def _interval_text(sampling_frequency_hz: float) -> str:
    """Return the header's sampling interval in microseconds, whole when it is whole."""
    sampling_interval_us = 1_000_000.0 / sampling_frequency_hz
    if not math.isfinite(sampling_interval_us) or round(sampling_interval_us, 6) == 0:
        raise ValueError("sampling_frequency_hz cannot yield a usable BrainVision interval.")
    if abs(sampling_interval_us - round(sampling_interval_us)) < 1e-9:
        return str(int(round(sampling_interval_us)))
    return f"{sampling_interval_us:.6f}"


def _marker_lines(events: Sequence[BidsEventRecord], sampling_frequency_hz: float) -> list[str]:
    """``Stimulus`` marker lines for the events, ordered by onset and numbered from 2."""
    lines = []
    for idx, ev in enumerate(sorted(events, key=lambda e: e.onset_s), start=2):
        try:
            pos_1based = max(1, round(ev.onset_s * sampling_frequency_hz) + 1)
            dur_pts = max(1, round(ev.duration_s * sampling_frequency_hz))
        except OverflowError as exc:
            raise ValueError("BrainVision marker timing exceeds the numeric range.") from exc
        desc = _encode_label(ev.trial_type)
        lines.append(f"Mk{idx}=Stimulus,{desc},{pos_1based},{dur_pts},0")
    return lines


def _packed_samples(samples_uv: Sequence[Sequence[float]], n_channels: int) -> bytearray:
    """Return the sample matrix as little-endian float32, multiplexed by sample."""
    frame = struct.Struct(f"<{n_channels}f")
    payload = bytearray(frame.size * len(samples_uv))
    try:
        for index, row in enumerate(samples_uv):
            if len(row) != n_channels:
                raise ValueError("Each EEG sample row must match channel count.")
            values = list(map(float, row))
            for value in values:
                if not math.isfinite(value):
                    raise ValueError("BrainVision samples must be finite numbers.")
                # Half the smallest subnormal rounds to zero under ties-to-even.
                if -(2.0**-150) <= value <= 2.0**-150 and value != 0.0:
                    raise ValueError("BrainVision sample would round to zero in float32.")
            frame.pack_into(payload, index * frame.size, *values)
    except OverflowError as exc:
        raise ValueError("BrainVision sample exceeds the float32 range.") from exc
    return payload


def write_brainvision_eeg(
    eeg_dir: Path,
    stem: str,
    *,
    channels: Sequence[BidsChannelSpec],
    samples_uv: Sequence[Sequence[float]],
    sampling_frequency_hz: float,
    events: Sequence[BidsEventRecord] = (),
) -> tuple[Path, Path, Path]:
    """Write a BrainVision 1.0 recording (``.vhdr``, ``.vmrk``, ``.eeg``).

    The marker file starts with one ``New Segment`` marker at the first sample and no
    acquisition date, so no clock time reaches the dataset. Events follow, ordered by
    onset, as ``Stimulus`` markers. Commas in channel names and marker descriptions
    use the BrainVision comma placeholder. Literal placeholders, nonprintable
    labels and commas in units are refused before writing. The file stem must
    be a printable name without directory components.

    Parameters
    ----------
    eeg_dir : Path
        Existing directory that receives the three files.
    stem : str
        BIDS file-name stem; the files are ``<stem>_eeg.vhdr``, ``.vmrk`` and ``.eeg``.
    channels : Sequence[BidsChannelSpec]
        Ordered channels; their names and units go into the header.
    samples_uv : Sequence[Sequence[float]]
        Sample-major matrix of finite microvolt values, one value per channel.
        A nonzero value must remain finite and nonzero when rounded to float32.
    sampling_frequency_hz : float
        Positive, finite sampling rate.
    events : Sequence[BidsEventRecord]
        Event annotations written as markers.

    Returns
    -------
    tuple[Path, Path, Path]
        The header, marker and binary file paths.

    Raises
    ------
    ValueError
        When the rate is not positive and finite, there are no channels or samples, a
        row does not match the channel count, or the samples, interval or marker
        positions cannot be represented. Numeric checks precede every file write.
    """
    sampling_frequency_hz = _positive_rate(sampling_frequency_hz)
    n_channels = len(channels)
    if n_channels == 0:
        raise ValueError("BrainVision export requires at least one channel.")
    if not samples_uv:
        raise ValueError("BrainVision export requires at least one sample row.")

    _sibling_file_name(stem, "stem")
    eeg_file = eeg_dir / f"{stem}_eeg.eeg"
    vhdr_file = eeg_dir / f"{stem}_eeg.vhdr"
    vmrk_file = eeg_dir / f"{stem}_eeg.vmrk"

    interval_str = _interval_text(sampling_frequency_hz)
    vhdr_lines = [
        "Brain Vision Data Exchange Header File Version 1.0",
        "; Exported by Fluctara BIDS-EEG v1.9.0 exporter",
        "",
        "[Common Infos]",
        "Codepage=UTF-8",
        f"DataFile={eeg_file.name}",
        f"MarkerFile={vmrk_file.name}",
        "DataFormat=BINARY",
        "DataOrientation=MULTIPLEXED",
        f"NumberOfChannels={n_channels}",
        f"SamplingInterval={interval_str}",
        "",
        "[Binary Infos]",
        "BinaryFormat=IEEE_FLOAT_32",
        "",
        "[Channel Infos]",
    ]
    for idx, ch in enumerate(channels, start=1):
        name = _encode_label(ch.name)
        unit = _encode_label(ch.units or "uV", allow_comma=False)
        vhdr_lines.append(f"Ch{idx}={name},,1,{unit}")

    vmrk_lines = [
        "Brain Vision Data Exchange Marker File, Version 1.0",
        "",
        "[Common Infos]",
        "Codepage=UTF-8",
        f"DataFile={eeg_file.name}",
        "",
        "[Marker Infos]",
        "Mk1=New Segment,,1,1,0",
    ]
    vmrk_lines.extend(_marker_lines(events, sampling_frequency_hz))
    payload = _packed_samples(samples_uv, n_channels)

    eeg_file.write_bytes(payload)
    vhdr_file.write_text("\n".join(vhdr_lines) + "\n", encoding="utf-8")
    vmrk_file.write_text("\n".join(vmrk_lines) + "\n", encoding="utf-8")
    return vhdr_file, vmrk_file, eeg_file


def _sibling_file_name(value: str, key: str) -> str:
    """Return a header file reference that names a file beside the header, or refuse it.

    Parameters
    ----------
    value : str
        The ``DataFile`` or ``MarkerFile`` value read from the header.
    key : str
        The header key, for the error message.

    Returns
    -------
    str
        The bare file name.

    Raises
    ------
    ValueError
        When the value is nonprintable, empty, ``.`` or ``..``, or carries any path component.
    """
    if not value.isprintable() or value in {"", ".", ".."} or "/" in value or "\\" in value:
        raise ValueError(f"BrainVision {key} must name a file beside the header, got {value!r}.")
    return value


def _channel_entry(value: str) -> tuple[str, float]:
    """Channel name with commas restored, and its resolution (1 for an empty field)."""
    fields = value.split(",", 3)
    if len(fields) < 3 or not fields[0].strip():
        raise ValueError("Missing BrainVision channel name or resolution field.")
    resolution = float(fields[2] or "1")
    if not math.isfinite(resolution) or resolution <= 0:
        raise ValueError("BrainVision channel resolution must be finite and positive.")
    return fields[0].replace(r"\1", ","), resolution


def _scaled_rows(data_path: Path, scales: Sequence[float]) -> list[list[float]]:
    """Read the multiplexed float32 payload and apply each channel's resolution."""
    frame = struct.Struct(f"<{len(scales)}f")
    calibrate = any(factor != 1.0 for factor in scales)
    rows: list[list[float]] = []
    with data_path.open("rb") as stream:
        while block := stream.read(frame.size * 1024):
            if len(block) % frame.size:
                raise ValueError("BrainVision binary payload length is empty or misaligned.")
            for row in frame.iter_unpack(block):
                if not all(map(math.isfinite, row)):
                    raise ValueError("BrainVision binary payload contains non-finite samples.")
                values = list(row)
                if calibrate:
                    for index, factor in enumerate(scales):
                        values[index] *= factor
                        if not math.isfinite(values[index]) or (row[index] and not values[index]):
                            raise ValueError("BrainVision sample cannot be scaled without loss.")
                rows.append(values)
    if not rows:
        raise ValueError("BrainVision binary payload length is empty or misaligned.")
    return rows


def read_brainvision_eeg(vhdr_file: Path) -> tuple[list[str], float, list[list[float]]]:
    """Read and validate a BrainVision 1.0 ``IEEE_FLOAT_32`` EEG recording.

    Parameters
    ----------
    vhdr_file : Path
        The ``.vhdr`` header; its data and marker files must sit beside it.

    Returns
    -------
    tuple[list[str], float, list[list[float]]]
        Channel names in numeric column order with commas restored, the sampling
        rate in hertz and the sample-major matrix in each channel's declared
        unit. Each stored value is multiplied by its channel resolution
        (default 1 for an empty field).

    Raises
    ------
    ValueError
        When the header magic, format, orientation, channel count, resolution, interval or file
        references are missing or wrong, a referenced file is absent, the marker header
        is malformed, or the binary payload is empty, misaligned or not finite,
        or scaling overflows or rounds a nonzero sample to zero.
    """
    text = vhdr_file.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or "Brain Vision Data Exchange Header File" not in lines[0]:
        raise ValueError("Missing BrainVision 1.0 header magic line.")
    data_file_name = ""
    marker_file_name = ""
    data_format = ""
    data_orientation = ""
    n_channels = 0
    sampling_interval_us = 0.0
    binary_format = ""
    labels: dict[str, tuple[str, float]] = {}
    section = ""
    for raw_line in lines[1:]:
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        if section == "Common Infos":
            if key == "DataFile":
                data_file_name = _sibling_file_name(val, key)
            elif key == "MarkerFile":
                marker_file_name = _sibling_file_name(val, key)
            elif key == "DataFormat":
                data_format = val
            elif key == "DataOrientation":
                data_orientation = val
            elif key == "NumberOfChannels":
                n_channels = int(val)
            elif key == "SamplingInterval":
                sampling_interval_us = float(val)
        elif section == "Binary Infos" and key == "BinaryFormat":
            binary_format = val
        elif section == "Channel Infos" and key.startswith("Ch"):
            if key in labels:
                raise ValueError("Duplicate BrainVision channel number.")
            labels[key] = _channel_entry(val)

    if (
        data_format != "BINARY"
        or data_orientation != "MULTIPLEXED"
        or binary_format != "IEEE_FLOAT_32"
        or n_channels <= 0
        or len(labels) != n_channels
        or not math.isfinite(sampling_interval_us)
        or sampling_interval_us <= 0
        or not math.isfinite(1_000_000.0 / sampling_interval_us)
        or not data_file_name
        or not marker_file_name
    ):
        raise ValueError("Unsupported or malformed BrainVision header.")

    try:
        ordered = [labels[f"Ch{index}"] for index in range(1, n_channels + 1)]
    except KeyError as exc:
        raise ValueError(
            "BrainVision channel numbers must run from 1 to NumberOfChannels."
        ) from exc

    channels = [name for name, _ in ordered]
    scales = [factor for _, factor in ordered]
    data_path = vhdr_file.parent / data_file_name
    marker_path = vhdr_file.parent / marker_file_name
    if not data_path.is_file():
        raise ValueError(f"Referenced BrainVision DataFile {data_file_name!r} is missing.")
    if not marker_path.is_file():
        raise ValueError(f"Referenced BrainVision MarkerFile {marker_file_name!r} is missing.")
    vmrk_lines = marker_path.read_text(encoding="utf-8").splitlines()
    if not vmrk_lines or "Brain Vision Data Exchange Marker File" not in vmrk_lines[0]:
        raise ValueError("Malformed BrainVision marker file header.")

    rows = _scaled_rows(data_path, scales)
    return channels, 1_000_000.0 / sampling_interval_us, rows
