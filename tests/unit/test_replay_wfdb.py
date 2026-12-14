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

from fluctara.replay.wfdb import WfdbReader, _parse_header
from tests.unit._wfdb_fixture import write_wfdb


@pytest.mark.parametrize("fmt", [16, 212])
def test_round_trip_and_checksum(tmp_path: Path, fmt: int) -> None:
    """Decode format-16 and format-212 records and verify header checksums."""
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
    """Windowed reads spanning byte-pair boundaries match full-signal slices."""
    ch0 = np.arange(-30, 30, dtype=np.int32)
    ch1 = np.arange(30, -30, -1, dtype=np.int32)
    path = write_wfdb(tmp_path / "w.hea", [ch0, ch1], fmt=fmt)
    with WfdbReader(path) as reader:
        full = reader.read_physical(1)
        # window spans a 212 byte-pair boundary
        assert np.allclose(reader.read_physical(1, start=7, count=11), full[7:18])
        assert np.allclose(reader.read_physical(1, start=0, count=1), full[0:1])


def test_gain_default_when_zero(tmp_path: Path) -> None:
    """Header gain of zero defaults to 200.0 adu/mV."""
    ch0 = np.array([200, 400, -200, 0, 100], dtype=np.int32)
    path = write_wfdb(tmp_path / "g.hea", [ch0], gain=0.0)  # header records 0 → default 200
    with WfdbReader(path) as reader:
        assert reader.header.signals[0].gain == 200.0
        assert np.allclose(reader.read_physical(0), ch0 / 200.0)


def test_count_none_and_zero(tmp_path: Path) -> None:
    """Omitting count reads to the end and count zero returns an empty array."""
    ch0 = np.arange(10, dtype=np.int32)
    path = write_wfdb(tmp_path / "c.hea", [ch0])
    with WfdbReader(path) as reader:
        assert len(reader.read_physical(0, start=4)) == 6
        assert reader.read_physical(0, start=2, count=0).shape == (0,)


@pytest.mark.parametrize(("start", "count"), [(-1, 2), (0, -1), (8, 5)])
def test_out_of_range_raises(tmp_path: Path, start: int, count: int) -> None:
    """Out-of-range sample windows raise ValueError."""
    path = write_wfdb(tmp_path / "o.hea", [np.arange(10, dtype=np.int32)])
    with WfdbReader(path) as reader, pytest.raises(ValueError, match="out of range"):
        reader.read_physical(0, start=start, count=count)


def test_checksum_mismatch_detected(tmp_path: Path) -> None:
    """Corrupting a byte in the signal file fails checksum verification."""
    path = write_wfdb(tmp_path / "m.hea", [np.arange(10, dtype=np.int32)])
    dat = path.with_suffix(".dat")
    raw = bytearray(dat.read_bytes())
    raw[0] ^= 0xFF  # corrupt one byte
    dat.write_bytes(bytes(raw))
    with WfdbReader(path) as reader:
        assert reader.verify_checksum(0) is False


def test_header_skips_comments_and_blanks(tmp_path: Path) -> None:
    """Ignore blank lines and comment lines when parsing a WFDB header."""
    path = write_wfdb(tmp_path / "h.hea", [np.arange(6, dtype=np.int32)])
    text = path.read_text()
    path.write_text("# a comment\n  # indented comment\n\n" + text)
    header = _parse_header(path)
    assert header.record_name == "h"
    assert header.n_signals == 1


def test_empty_header_rejected(tmp_path: Path) -> None:
    """Reject WFDB headers containing only comments or blank lines."""
    path = tmp_path / "e.hea"
    path.write_text("# only a comment\n")
    with pytest.raises(ValueError, match="empty WFDB header"):
        _parse_header(path)


def test_too_few_signal_lines_rejected(tmp_path: Path) -> None:
    """Reject WFDB headers whose signal count exceeds available lines."""
    path = tmp_path / "f.hea"
    path.write_text("rec 2 250 10\nfile.dat 16 200 12 0 0 0 0 ECG0\n")
    with pytest.raises(ValueError, match="declares 2 signals"):
        _parse_header(path)


def test_unparseable_format_rejected(tmp_path: Path) -> None:
    """Reject WFDB signal lines with non-numeric format specifiers."""
    path = tmp_path / "p.hea"
    path.write_text("rec 1 250 10\nfile.dat x16 200 12 0 0 0 0 ECG0\n")
    with pytest.raises(ValueError, match="unparseable WFDB signal format"):
        _parse_header(path)


def test_mixed_formats_rejected(tmp_path: Path) -> None:
    """Reject WFDB headers mixing different sample formats across signals."""
    path = tmp_path / "mix.hea"
    path.write_text("rec 2 250 4\nrec.dat 16 200 12 0 0 0 0 A\nrec.dat 212 200 12 0 0 0 0 B\n")
    (tmp_path / "rec.dat").write_bytes(b"\x00" * 32)
    with pytest.raises(NotImplementedError, match="mixed WFDB signal formats"):
        WfdbReader(path)


def test_unsupported_format_rejected(tmp_path: Path) -> None:
    """Reject WFDB sample formats other than 16 and 212."""
    path = tmp_path / "u.hea"
    path.write_text("rec 1 250 4\nrec.dat 80 200 12 0 0 0 0 A\n")
    (tmp_path / "rec.dat").write_bytes(b"\x00" * 8)
    with pytest.raises(NotImplementedError, match="format 80"):
        WfdbReader(path)


def test_minimal_record_line_defaults(tmp_path: Path) -> None:
    """Apply default sample rate, length, gain, and label on minimal headers."""
    # record line without fs/nsamp, signal line without trailing fields
    path = tmp_path / "min.hea"
    path.write_text("rec 1\nrec.dat 16\n")
    header = _parse_header(path)
    assert header.sample_rate == 250.0
    assert header.n_samples == 0
    assert header.signals[0].gain == 200.0
    assert header.signals[0].label == "rec.dat"


def test_channel_bounds_header_invariants_and_truncation_rejected(tmp_path: Path) -> None:
    """Reject bad channels, boolean bounds, malformed headers, multi-file, and truncated data."""
    short_rec = tmp_path / "short_rec.hea"
    short_rec.write_text("only_name\n")
    with pytest.raises(ValueError, match="malformed WFDB record line"):
        _parse_header(short_rec)

    zero_sig = tmp_path / "zero_sig.hea"
    zero_sig.write_text("rec 0 250 4\n")
    with pytest.raises(ValueError, match="declares 0 signals"):
        _parse_header(zero_sig)

    zero_fs = tmp_path / "zero_fs.hea"
    zero_fs.write_text("rec 1 0 4\nrec.dat 16\n")
    with pytest.raises(ValueError, match="sample rate"):
        _parse_header(zero_fs)

    neg_fs = tmp_path / "neg_fs.hea"
    neg_fs.write_text("rec 1 -50 4\nrec.dat 16\n")
    with pytest.raises(ValueError, match="sample rate"):
        _parse_header(neg_fs)

    nan_fs = tmp_path / "nan_fs.hea"
    nan_fs.write_text("rec 1 nan 4\nrec.dat 16\n")
    with pytest.raises(ValueError, match="sample rate"):
        _parse_header(nan_fs)

    neg_nsamp = tmp_path / "neg_nsamp.hea"
    neg_nsamp.write_text("rec 1 250 -4\nrec.dat 16\n")
    with pytest.raises(ValueError, match="sample count"):
        _parse_header(neg_nsamp)

    short_sig = tmp_path / "short_sig.hea"
    short_sig.write_text("rec 1 250 4\nrec.dat\n")
    with pytest.raises(ValueError, match="malformed WFDB signal line"):
        _parse_header(short_sig)

    neg_gain = tmp_path / "neg_gain.hea"
    neg_gain.write_text("rec 1 250 4\nrec.dat 16 -200\n")
    with pytest.raises(ValueError, match="signal gain"):
        _parse_header(neg_gain)

    inf_gain = tmp_path / "inf_gain.hea"
    inf_gain.write_text("rec 1 250 4\nrec.dat 16 inf\n")
    with pytest.raises(ValueError, match="signal gain"):
        _parse_header(inf_gain)

    multi_file = tmp_path / "multi.hea"
    multi_file.write_text("rec 2 250 4\na.dat 16 200 12 0 0 0 0 A\nb.dat 16 200 12 0 0 0 0 B\n")
    with pytest.raises(NotImplementedError, match="multi-file WFDB records"):
        WfdbReader(multi_file)

    zero_ok = tmp_path / "zero_ok.hea"
    zero_ok.write_text("rec 1 250 0\nrec.dat 16 200 12 0 0 0 0 A\n")
    with WfdbReader(zero_ok) as zero_reader:
        assert zero_reader.verify_checksum(0) is True

    zero_bad = tmp_path / "zero_bad.hea"
    zero_bad.write_text("rec 1 250 0\nrec.dat 16 200 12 0 0 5 0 A\n")
    with WfdbReader(zero_bad) as zero_bad_reader:
        assert zero_bad_reader.verify_checksum(0) is False

    two_path = write_wfdb(
        tmp_path / "two.hea",
        [np.arange(6, dtype=np.int32), np.arange(6, dtype=np.int32)],
    )
    with WfdbReader(two_path) as reader:
        with pytest.raises(ValueError, match="signal index"):
            reader.sample_rate(-1)
        with pytest.raises(ValueError, match="signal index"):
            reader.sample_rate(2)
        with pytest.raises(ValueError, match="signal index"):
            reader.sample_rate(True)
        with pytest.raises(ValueError, match="signal index"):
            reader.n_samples(-1)
        with pytest.raises(ValueError, match="signal index"):
            reader.n_samples(2)
        with pytest.raises(ValueError, match="signal index"):
            reader.n_samples(False)
        with pytest.raises(ValueError, match="signal index"):
            reader.read_physical(-1)
        with pytest.raises(ValueError, match="signal index"):
            reader.read_physical(2)
        with pytest.raises(ValueError, match="signal index"):
            reader.read_physical(True)
        with pytest.raises(ValueError, match="signal index"):
            reader.verify_checksum(-1)
        with pytest.raises(ValueError, match="signal index"):
            reader.verify_checksum(2)
        with pytest.raises(ValueError, match="signal index"):
            reader.verify_checksum(False)
        with pytest.raises(ValueError, match="integers, not booleans"):
            reader.read_physical(0, start=True, count=1)
        with pytest.raises(ValueError, match="integers, not booleans"):
            reader.read_physical(0, start=0, count=False)

    trunc16 = write_wfdb(
        tmp_path / "trunc16.hea",
        [np.arange(8, dtype=np.int32), np.arange(8, dtype=np.int32)],
        fmt=16,
    )
    trunc16.with_suffix(".dat").write_bytes(b"\x00" * 3)
    with WfdbReader(trunc16) as t16_reader:
        with pytest.raises(ValueError, match="truncated WFDB data"):
            t16_reader.read_physical(0)
        with pytest.raises(ValueError, match="truncated WFDB data"):
            t16_reader.verify_checksum(0)

    trunc212 = write_wfdb(
        tmp_path / "trunc212.hea",
        [np.arange(8, dtype=np.int32), np.arange(8, dtype=np.int32)],
        fmt=212,
    )
    trunc212.with_suffix(".dat").write_bytes(b"\x00" * 3)
    with WfdbReader(trunc212) as t212_reader:
        with pytest.raises(ValueError, match="truncated WFDB data"):
            t212_reader.read_physical(0)
        with pytest.raises(ValueError, match="truncated WFDB data"):
            t212_reader.verify_checksum(0)
