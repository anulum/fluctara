# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test EDF+ Annotations
"""Unit tests for the EDF+ time-stamped annotation-list (TAL) parser."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from tests.unit._edf_fixture import write_edf

from fluctara.replay.annotations import parse_tals, read_annotations
from fluctara.replay.edf import EdfReader


def _field(value: object, width: int) -> bytes:
    return str(value).ljust(width)[:width].encode("ascii")


def _write_edf_plus(path: Path, tal: bytes) -> Path:
    """Write a minimal EDF+ file with a single 'EDF Annotations' channel."""
    if len(tal) % 2:
        tal += b"\x00"
    samples = len(tal) // 2
    fixed = (
        _field("0", 8)
        + _field("x", 80)
        + _field("x", 80)
        + _field("01.01.24", 8)
        + _field("00.00.00", 8)
        + _field(256 * 2, 8)
        + _field("EDF+C", 44)
        + _field(1, 8)
        + _field("1", 8)
        + _field(1, 4)
    )
    signal = (
        _field("EDF Annotations", 16)
        + _field("", 80)
        + _field("", 8)
        + _field(-1, 8)
        + _field(1, 8)
        + _field(-32768, 8)
        + _field(32767, 8)
        + _field("", 80)
        + _field(samples, 8)
        + _field("", 32)
    )
    path.write_bytes(fixed + signal + tal)
    return path


def test_parse_single_annotation() -> None:
    tal = b"+0\x1530630\x14Sleep stage W\x14\x00"
    anns = parse_tals(tal)
    assert len(anns) == 1
    assert anns[0].onset_s == 0.0
    assert anns[0].duration_s == 30630.0
    assert anns[0].text == "Sleep stage W"


def test_parse_without_duration() -> None:
    anns = parse_tals(b"+12.5\x14Lights off\x14\x00")
    assert anns[0].onset_s == 12.5
    assert anns[0].duration_s == 0.0
    assert anns[0].text == "Lights off"


def test_time_keeping_tal_is_dropped() -> None:
    # leading time-keeping marker has empty text
    anns = parse_tals(b"+0\x14\x14\x00+30\x1560\x14Sleep stage 2\x14\x00")
    assert [a.text for a in anns] == ["Sleep stage 2"]


def test_multiple_texts_in_one_tal() -> None:
    anns = parse_tals(b"+5\x1510\x14Apnea\x14Arousal\x14\x00")
    assert [a.text for a in anns] == ["Apnea", "Arousal"]
    assert all(a.onset_s == 5.0 and a.duration_s == 10.0 for a in anns)


def test_chunk_without_delimiter_skipped() -> None:
    # trailing padding / garbage without 0x14 is ignored
    assert parse_tals(b"\x00\x00garbage\x00") == []


def test_read_annotations_from_edf_plus(tmp_path: Path) -> None:
    tal = b"+0\x14\x14\x00+0\x1530\x14Sleep stage W\x14\x00+30\x1560\x14Sleep stage 1\x14\x00"
    path = _write_edf_plus(tmp_path / "hyp.edf", tal)
    with EdfReader(path) as reader:
        anns = read_annotations(reader)
    assert [(a.onset_s, a.duration_s, a.text) for a in anns] == [
        (0.0, 30.0, "Sleep stage W"),
        (30.0, 60.0, "Sleep stage 1"),
    ]


def test_read_annotations_missing_channel_raises(tmp_path: Path) -> None:
    path = write_edf(tmp_path / "plain.edf", [np.zeros(100)], [100], 1)
    with EdfReader(path) as reader, pytest.raises(ValueError, match="EDF Annotations"):
        read_annotations(reader)
