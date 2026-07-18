# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WFDB Reader
"""Unit tests for the dependency-free WFDB reader (hermetic synthetic fixtures)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from tests.unit._wfdb_fixture import write_wfdb

from fluctara.replay.wfdb import WfdbReader, _parse_header


@pytest.mark.parametrize("fmt", [16, 212])
def test_round_trip_and_checksum(tmp_path: Path, fmt: int) -> None:
    ch0 = np.array([0, 100, -100, 2047, -2048, 5, 5, -3], dtype=np.int32)
    ch1 = np.array([1, -1, 50, -50, 10, 10, 2000, -2000], dtype=np.int32)
    path = write_wfdb(tmp_path / "r.hea", [ch0, ch1], fmt=fmt, gain=200.0)
    with WfdbReader(path) as reader:
        assert reader.n_signals == 2
        assert reader.signal_labels == ("ECG0", "ECG1")
        assert reader.sample_rate() == 250.0
        assert reader.n_samples() == 8
        assert reader.verify_checksum(0) is True
        assert reader.verify_checksum(1) is True
        assert np.allclose(reader.read_physical(0), ch0 / 200.0)
        assert np.allclose(reader.read_physical(1), ch1 / 200.0)


@pytest.mark.parametrize("fmt", [16, 212])
def test_windowed_read_parity(tmp_path: Path, fmt: int) -> None:
    ch0 = np.arange(-30, 30, dtype=np.int32)
    ch1 = np.arange(30, -30, -1, dtype=np.int32)
    path = write_wfdb(tmp_path / "w.hea", [ch0, ch1], fmt=fmt)
    with WfdbReader(path) as reader:
        full = reader.read_physical(1)
        # window spans a 212 byte-pair boundary
        assert np.allclose(reader.read_physical(1, start=7, count=11), full[7:18])
        assert np.allclose(reader.read_physical(1, start=0, count=1), full[0:1])


def test_gain_default_when_zero(tmp_path: Path) -> None:
    ch0 = np.array([200, 400, -200, 0, 100], dtype=np.int32)
    path = write_wfdb(tmp_path / "g.hea", [ch0], gain=0.0)  # header records 0 → default 200
    with WfdbReader(path) as reader:
        assert reader.header.signals[0].gain == 200.0
        assert np.allclose(reader.read_physical(0), ch0 / 200.0)


def test_count_none_and_zero(tmp_path: Path) -> None:
    ch0 = np.arange(10, dtype=np.int32)
    path = write_wfdb(tmp_path / "c.hea", [ch0])
    with WfdbReader(path) as reader:
        assert len(reader.read_physical(0, start=4)) == 6
        assert reader.read_physical(0, start=2, count=0).shape == (0,)


@pytest.mark.parametrize(("start", "count"), [(-1, 2), (0, -1), (8, 5)])
def test_out_of_range_raises(tmp_path: Path, start: int, count: int) -> None:
    path = write_wfdb(tmp_path / "o.hea", [np.arange(10, dtype=np.int32)])
    with WfdbReader(path) as reader, pytest.raises(ValueError, match="out of range"):
        reader.read_physical(0, start=start, count=count)


def test_checksum_mismatch_detected(tmp_path: Path) -> None:
    path = write_wfdb(tmp_path / "m.hea", [np.arange(10, dtype=np.int32)])
    dat = path.with_suffix(".dat")
    raw = bytearray(dat.read_bytes())
    raw[0] ^= 0xFF  # corrupt one byte
    dat.write_bytes(bytes(raw))
    with WfdbReader(path) as reader:
        assert reader.verify_checksum(0) is False


def test_header_skips_comments_and_blanks(tmp_path: Path) -> None:
    path = write_wfdb(tmp_path / "h.hea", [np.arange(6, dtype=np.int32)])
    text = path.read_text()
    path.write_text("# a comment\n\n" + text)
    header = _parse_header(path)
    assert header.record_name == "h"
    assert header.n_signals == 1


def test_empty_header_rejected(tmp_path: Path) -> None:
    path = tmp_path / "e.hea"
    path.write_text("# only a comment\n")
    with pytest.raises(ValueError, match="empty WFDB header"):
        _parse_header(path)


def test_too_few_signal_lines_rejected(tmp_path: Path) -> None:
    path = tmp_path / "f.hea"
    path.write_text("rec 2 250 10\nfile.dat 16 200 12 0 0 0 0 ECG0\n")
    with pytest.raises(ValueError, match="declares 2 signals"):
        _parse_header(path)


def test_unparseable_format_rejected(tmp_path: Path) -> None:
    path = tmp_path / "p.hea"
    path.write_text("rec 1 250 10\nfile.dat x16 200 12 0 0 0 0 ECG0\n")
    with pytest.raises(ValueError, match="unparseable WFDB signal format"):
        _parse_header(path)


def test_mixed_formats_rejected(tmp_path: Path) -> None:
    path = tmp_path / "mix.hea"
    path.write_text("rec 2 250 4\nrec.dat 16 200 12 0 0 0 0 A\nrec.dat 212 200 12 0 0 0 0 B\n")
    (tmp_path / "rec.dat").write_bytes(b"\x00" * 32)
    with pytest.raises(NotImplementedError, match="mixed WFDB signal formats"):
        WfdbReader(path)


def test_unsupported_format_rejected(tmp_path: Path) -> None:
    path = tmp_path / "u.hea"
    path.write_text("rec 1 250 4\nrec.dat 80 200 12 0 0 0 0 A\n")
    (tmp_path / "rec.dat").write_bytes(b"\x00" * 8)
    with pytest.raises(NotImplementedError, match="format 80"):
        WfdbReader(path)


def test_minimal_record_line_defaults(tmp_path: Path) -> None:
    # record line without fs/nsamp, signal line without trailing fields
    path = tmp_path / "min.hea"
    path.write_text("rec 1\nrec.dat 16\n")
    header = _parse_header(path)
    assert header.sample_rate == 250.0
    assert header.n_samples == 0
    assert header.signals[0].gain == 200.0
    assert header.signals[0].label == "rec.dat"
