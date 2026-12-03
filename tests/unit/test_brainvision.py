# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainVision Core Data Format 1.0 codec tests
"""The BrainVision marker file carries no clock time, and the reader stays beside the header."""

from __future__ import annotations

from pathlib import Path

import pytest

from fluctara.research import BidsChannelSpec, read_brainvision_eeg, write_brainvision_eeg


def _write(tmp_path: Path) -> Path:
    """Write a two-sample, one-channel recording and return its header."""
    vhdr, _vmrk, _eeg = write_brainvision_eeg(
        tmp_path,
        "sub-x_task-t",
        channels=(BidsChannelSpec(name="Cz"),),
        samples_uv=((1.0,), (2.0,)),
        sampling_frequency_hz=250.0,
    )
    return vhdr


def test_the_marker_file_starts_a_segment_without_an_acquisition_date(tmp_path: Path) -> None:
    """The ``New Segment`` marker carries no date (v2 wrote a fixed 2026-01-01)."""
    _write(tmp_path)
    markers = (tmp_path / "sub-x_task-t_eeg.vmrk").read_text(encoding="utf-8").splitlines()
    assert "Mk1=New Segment,,1,1,0" in markers
    assert not [line for line in markers if line.startswith("Mk1=") and line.count(",") > 4]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("DataFile", "../outside.eeg"),
        ("DataFile", "sub/inside.eeg"),
        ("MarkerFile", "..\\outside.vmrk"),
        ("MarkerFile", ".."),
        ("DataFile", ""),
    ],
)
def test_the_reader_refuses_a_data_or_marker_reference_that_leaves_the_header_directory(
    tmp_path: Path, key: str, value: str
) -> None:
    """``DataFile`` and ``MarkerFile`` must be bare names beside the header (v2 followed paths)."""
    vhdr = _write(tmp_path)
    lines = vhdr.read_text(encoding="utf-8").splitlines()
    patched = [f"{key}={value}" if line.startswith(f"{key}=") else line for line in lines]
    vhdr.write_text("\n".join(patched) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=f"BrainVision {key} must name a file beside the header"):
        read_brainvision_eeg(vhdr)


def test_a_written_recording_reads_back_exactly(tmp_path: Path) -> None:
    """Channel names, rate and samples survive a write and a read unchanged."""
    channels, rate, rows = read_brainvision_eeg(_write(tmp_path))
    assert channels == ["Cz"]
    assert rate == 250.0
    assert rows == [[1.0], [2.0]]


def test_the_reader_ignores_sections_and_keys_it_does_not_use(tmp_path: Path) -> None:
    """Unknown sections and non-channel keys in the header do not disturb the read."""
    vhdr = _write(tmp_path)
    text = vhdr.read_text(encoding="utf-8").replace(
        "[Channel Infos]", "[Comment]\nRecorder=anything\n\n[Channel Infos]\nNote=ignored"
    )
    vhdr.write_text(text, encoding="utf-8")
    channels, _rate, rows = read_brainvision_eeg(vhdr)
    assert channels == ["Cz"]
    assert rows == [[1.0], [2.0]]
