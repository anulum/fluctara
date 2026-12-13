# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainVision recording integrity
"""Exercise numeric limits, multiplexing and file consistency through the public codec."""

from __future__ import annotations

import math
import struct
from pathlib import Path

import pytest

from fluctara.research import (
    BidsChannelSpec,
    BidsEventRecord,
    read_brainvision_eeg,
    write_brainvision_eeg,
)

CHANNELS = (BidsChannelSpec(name="Cz"), BidsChannelSpec(name="Fz"))
STEM = "sub-01_task-rest"


def save(directory: Path) -> tuple[Path, Path, Path]:
    """Write a complete recording with two channels and a stimulus."""
    return write_brainvision_eeg(
        directory,
        STEM,
        channels=CHANNELS,
        samples_uv=((1.0, -2.0), (3.0, 4.0)),
        sampling_frequency_hz=250,
        events=(BidsEventRecord(0.004, 0.004, "stimulus"),),
    )


@pytest.mark.parametrize("sample", [1e40, -(10**400), 2.0**-150, -1e-100, math.inf, math.nan])
def test_unrepresentable_sample_preserves_recording(tmp_path: Path, sample: float) -> None:
    """Reject overflow and loss of a nonzero signal even in the last channel."""
    files = save(tmp_path)
    original = [path.read_bytes() for path in files]
    with pytest.raises(ValueError, match="BrainVision"):
        write_brainvision_eeg(
            tmp_path,
            STEM,
            channels=CHANNELS,
            samples_uv=((5.0, 6.0), (7.0, sample)),
            sampling_frequency_hz=250,
        )
    assert [path.read_bytes() for path in files] == original


@pytest.mark.parametrize("rate", [0.0, math.nan, 5e-324, 1e15, 10**400])
def test_invalid_clock_writes_nothing(tmp_path: Path, rate: float) -> None:
    """A rate must yield a finite and positive interval in the serialized header."""
    with pytest.raises(ValueError, match="sampling_frequency_hz"):
        write_brainvision_eeg(
            tmp_path, STEM, channels=CHANNELS, samples_uv=((1.0, 2.0),), sampling_frequency_hz=rate
        )
    assert list(tmp_path.iterdir()) == []


def test_marker_overflow_preserves_recording(tmp_path: Path) -> None:
    """An invalid marker position cannot replace the signal or its header."""
    paths = save(tmp_path)
    before = [path.read_bytes() for path in paths]
    with pytest.raises(ValueError, match="marker"):
        write_brainvision_eeg(
            tmp_path,
            STEM,
            channels=CHANNELS,
            samples_uv=((0.0, 1.0),),
            sampling_frequency_hz=128,
            events=(BidsEventRecord(1e308, 1.0, "late"),),
        )
    assert [path.read_bytes() for path in paths] == before


def test_float32_limits_and_signed_zero_round_trip(tmp_path: Path) -> None:
    """Check the smallest subnormal, largest finite value, signed zero and channel order."""
    largest = float.fromhex("0x1.fffffep127")
    samples = ((2.0**-149, -largest), (-0.0, 0.0), (1.25, -9.5))
    header, _, signal = write_brainvision_eeg(
        tmp_path, STEM, channels=CHANNELS, samples_uv=samples, sampling_frequency_hz=256
    )
    assert signal.read_bytes() == struct.pack("<6f", 2.0**-149, -largest, -0.0, 0.0, 1.25, -9.5)
    names, rate, decoded = read_brainvision_eeg(header)
    assert names == ["Cz", "Fz"] and rate == 256
    assert decoded == [list(row) for row in samples]
    assert math.copysign(1, decoded[1][0]) == -1


def test_invalid_dimensions_leave_no_files(tmp_path: Path) -> None:
    """Reject empty and ragged recordings before writing any component."""
    with pytest.raises(ValueError, match="one channel"):
        write_brainvision_eeg(
            tmp_path, STEM, channels=(), samples_uv=((),), sampling_frequency_hz=250
        )
    with pytest.raises(ValueError, match="sample row"):
        write_brainvision_eeg(
            tmp_path, STEM, channels=CHANNELS, samples_uv=(), sampling_frequency_hz=250
        )
    with pytest.raises(ValueError, match="channel count"):
        write_brainvision_eeg(
            tmp_path, STEM, channels=CHANNELS, samples_uv=((1.0,),), sampling_frequency_hz=250
        )
    assert list(tmp_path.iterdir()) == []


def test_missing_or_damaged_recording_parts(tmp_path: Path) -> None:
    """Verify failures for absent components, corrupt markers and incomplete samples."""
    header, marker, signal = save(tmp_path)
    signal.unlink()
    with pytest.raises(ValueError, match="DataFile"):
        read_brainvision_eeg(header)
    signal.write_bytes(struct.pack("<2f", 1.0, math.inf))
    marker.unlink()
    with pytest.raises(ValueError, match="MarkerFile"):
        read_brainvision_eeg(header)
    marker.write_text("truncated", encoding="utf-8")
    with pytest.raises(ValueError, match="marker file header"):
        read_brainvision_eeg(header)
    save(tmp_path)
    signal.write_bytes(struct.pack("<2f", 1.0, math.inf))
    with pytest.raises(ValueError, match="non-finite"):
        read_brainvision_eeg(header)
    signal.write_bytes(struct.pack("<f", 1.0))
    with pytest.raises(ValueError, match="misaligned"):
        read_brainvision_eeg(header)
    signal.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        read_brainvision_eeg(header)
    header.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="header magic"):
        read_brainvision_eeg(header)


@pytest.mark.parametrize("interval", ["0", "inf", "5e-324"])
def test_bad_interval_cannot_produce_infinite_rate(tmp_path: Path, interval: str) -> None:
    """Do not return an unusable sample clock to a reader."""
    header, _, _ = save(tmp_path)
    text = header.read_text(encoding="utf-8")
    header.write_text(
        text.replace("SamplingInterval=4000", f"ignored\nSamplingInterval={interval}"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="malformed"):
        read_brainvision_eeg(header)


def test_truncated_final_frame_is_rejected_after_complete_blocks(tmp_path: Path) -> None:
    """Preserve sample order across blocks and reject a partial last frame."""
    samples = [(float(i), -float(i)) for i in range(2051)]
    header, _, signal = write_brainvision_eeg(
        tmp_path, STEM, channels=CHANNELS, samples_uv=samples, sampling_frequency_hz=250
    )
    assert read_brainvision_eeg(header)[2] == [list(row) for row in samples]
    with signal.open("ab") as stream:
        stream.write(b"\x00")
    with pytest.raises(ValueError, match="misaligned"):
        read_brainvision_eeg(header)
