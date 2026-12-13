# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainVision channel calibration
"""Read independently encoded recordings with per-channel calibration."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from fluctara.research import read_brainvision_eeg


def _recording(folder: Path, first: str) -> Path:
    """Create a three-channel triplet with shuffled header lines and 1025 frames."""
    header = folder / "session.vhdr"
    header.write_text(
        "Brain Vision Data Exchange Header File Version 1.0\n"
        "[Common Infos]\nDataFile=session.eeg\nMarkerFile=session.vmrk\n"
        "DataFormat=BINARY\nDataOrientation=MULTIPLEXED\n"
        "NumberOfChannels=3\nSamplingInterval=4000\n"
        "[Binary Infos]\nBinaryFormat=IEEE_FLOAT_32\n"
        f"[Channel Infos]\nCh2=Fz,,2.5,uV\nCh3=Pz,,,uV\nCh1={first}\n",
        encoding="utf-8",
    )
    (folder / "session.vmrk").write_text(
        "Brain Vision Data Exchange Marker File, Version 1.0\n"
        "[Common Infos]\nDataFile=session.eeg\n[Marker Infos]\nMk1=New Segment,,1,1,0\n",
        encoding="utf-8",
    )
    (folder / "session.eeg").write_bytes(
        struct.pack("<3f", 12, -4, 7) * 1024 + struct.pack("<3f", -0.25, 0, -1)
    )
    return header


def test_resolution_follows_channel_number_across_blocks(tmp_path: Path) -> None:
    """Apply fractional, amplifying and default factors to the corresponding columns."""
    names, rate, rows = read_brainvision_eeg(_recording(tmp_path, "Cz,A1,5e-1,uV"))
    assert names == ["Cz", "Fz", "Pz"]
    assert rate == 250
    assert rows == [[6, -10, 7]] * 1024 + [[-0.125, 0, -1]]


@pytest.mark.parametrize(
    "channel",
    ["Cz", ",,1,uV", "Cz,,0", "Cz,,-1", "Cz,,NaN", "Cz,,inf", "Cz,,bad", "Cz,,1e308", "Cz,,5e-324"],
)
def test_invalid_channel_or_unrepresentable_amplitude(tmp_path: Path, channel: str) -> None:
    """Reject broken fields, overflow and nonzero samples scaled down to zero."""
    with pytest.raises(ValueError):
        read_brainvision_eeg(_recording(tmp_path, channel))
