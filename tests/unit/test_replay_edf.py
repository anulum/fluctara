# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test EDF Reader
"""Unit tests for the dependency-free EDF reader (hermetic synthetic fixtures)."""

from __future__ import annotations

import gc
import weakref
from pathlib import Path

import numpy as np
import pytest

from fluctara.replay.edf import EdfReader, EdfSignalHeader, _parse_header
from tests.unit._edf_fixture import DIG as _DIG
from tests.unit._edf_fixture import PHYS as _PHYS
from tests.unit._edf_fixture import write_edf as _write_edf


def test_header_fields(tmp_path: Path) -> None:
    """Parse fixed header metadata, labels, sample rate, and total length."""
    channel = np.linspace(-50.0, 50.0, 512)
    path = _write_edf(tmp_path / "a.edf", [channel], [256], 2)
    with EdfReader(path) as reader:
        assert reader.n_signals == 1
        assert reader.signal_labels == ("CH0",)
        assert reader.sample_rate(0) == 256.0
        assert reader.n_samples(0) == 512
        assert reader.header.n_records == 2
        assert reader.header.record_duration_s == 1.0
        assert reader.header.version == "0"


def test_physical_round_trip_within_quantisation(tmp_path: Path) -> None:
    """Recover physical samples within one 16-bit quantisation step."""
    t = np.arange(512)
    channel = 40.0 * np.sin(2 * np.pi * 10 * t / 256.0)
    path = _write_edf(tmp_path / "sine.edf", [channel], [256], 2)
    with EdfReader(path) as reader:
        recovered = reader.read_physical(0)
    quantum = (_PHYS[1] - _PHYS[0]) / (_DIG[1] - _DIG[0])
    assert np.max(np.abs(recovered - channel)) <= quantum


def test_window_matches_full_slice(tmp_path: Path) -> None:
    """Windowed physical read matches the corresponding full-signal slice."""
    channel = np.linspace(-80.0, 80.0, 512)
    path = _write_edf(tmp_path / "ramp.edf", [channel], [256], 2)
    with EdfReader(path) as reader:
        full = reader.read_physical(0)
        window = reader.read_physical(0, start=100, count=120)
        assert np.allclose(window, full[100:220])


def test_cross_record_window(tmp_path: Path) -> None:
    """Window spanning multiple EDF data records matches the full signal."""
    channel = np.linspace(0.0, 99.0, 300)
    path = _write_edf(tmp_path / "x.edf", [channel], [100], 3)
    with EdfReader(path) as reader:
        # window straddles record boundaries at 100 and 200
        window = reader.read_physical(0, start=90, count=120)
        full = reader.read_physical(0)
        assert np.allclose(window, full[90:210])


def test_count_none_reads_to_end(tmp_path: Path) -> None:
    """Omitting count reads from start to the end of the channel."""
    channel = np.linspace(-10.0, 10.0, 200)
    path = _write_edf(tmp_path / "e.edf", [channel], [100], 2)
    with EdfReader(path) as reader:
        assert len(reader.read_physical(0, start=50)) == 150


def test_zero_count_is_empty(tmp_path: Path) -> None:
    """Zero-length physical reads return an empty float64 array."""
    channel = np.zeros(100)
    path = _write_edf(tmp_path / "z.edf", [channel], [100], 1)
    with EdfReader(path) as reader:
        out = reader.read_physical(0, start=10, count=0)
    assert out.shape == (0,)


@pytest.mark.parametrize(
    ("start", "count"),
    [(-1, 10), (0, -5), (90, 20)],
)
def test_out_of_range_window_raises(tmp_path: Path, start: int, count: int) -> None:
    """Out-of-range sample windows raise ValueError."""
    channel = np.zeros(100)
    path = _write_edf(tmp_path / "r.edf", [channel], [100], 1)
    with EdfReader(path) as reader, pytest.raises(ValueError, match="out of range"):
        reader.read_physical(0, start=start, count=count)


def test_heterogeneous_sample_rates(tmp_path: Path) -> None:
    """Channels with distinct samples-per-record decode at their own rates."""
    fast = np.linspace(0.0, 40.0, 8)  # spr 4, 2 records
    slow = np.linspace(-40.0, 0.0, 4)  # spr 2, 2 records
    path = _write_edf(tmp_path / "h.edf", [fast, slow], [4, 2], 2)
    with EdfReader(path) as reader:
        assert reader.sample_rate(0) == 4.0
        assert reader.sample_rate(1) == 2.0
        assert np.allclose(reader.read_physical(0), fast, atol=0.1)
        assert np.allclose(reader.read_physical(1), slow, atol=0.1)


def test_gain_normal_and_degenerate() -> None:
    """Compute physical-per-digital gain and return zero when digital range collapses."""
    normal = EdfSignalHeader("x", "uV", -1.0, 1.0, -10, 10, 4, "", "")
    assert normal.gain == pytest.approx(0.1)
    degenerate = EdfSignalHeader("x", "uV", -1.0, 1.0, 5, 5, 4, "", "")
    assert degenerate.gain == 0.0


def test_close_is_idempotent(tmp_path: Path) -> None:
    """Repeated public closes release the actual memory map without retaining its owner."""
    channel = np.zeros(100)
    path = _write_edf(tmp_path / "c.edf", [channel], [100], 1)
    reader = EdfReader(path)
    try:
        mapping_ref = weakref.ref(reader._data)
        assert mapping_ref() is not None
        reader.close()
        gc.collect()
        assert mapping_ref() is None
        reader.close()
        assert mapping_ref() is None
    finally:
        reader.close()


def test_bdf_rejected(tmp_path: Path) -> None:
    """Reject 24-bit BDF files marked by leading byte 0xFF."""
    channel = np.zeros(100)
    path = _write_edf(tmp_path / "b.edf", [channel], [100], 1)
    raw = bytearray(path.read_bytes())
    raw[0] = 0xFF  # BDF marker
    path.write_bytes(bytes(raw))
    with pytest.raises(NotImplementedError, match="BDF"):
        EdfReader(path)


def test_truncated_fixed_header(tmp_path: Path) -> None:
    """Reject EDF files shorter than the 256-byte fixed header."""
    path = tmp_path / "t.edf"
    path.write_bytes(b"0" * 100)
    with pytest.raises(ValueError, match="truncated EDF fixed header"):
        _parse_header(path)


def test_zero_signals_rejected(tmp_path: Path) -> None:
    """Reject EDF headers declaring zero signals."""
    path = tmp_path / "n.edf"
    fixed = b"0".ljust(236) + b"1".ljust(8) + b"1.0".ljust(8) + b"0".ljust(4)
    path.write_bytes(fixed)
    with pytest.raises(ValueError, match="declares 0 signals"):
        _parse_header(path)


def test_truncated_signal_headers(tmp_path: Path) -> None:
    """Reject EDF files truncated inside the per-signal header block."""
    path = tmp_path / "s.edf"
    fixed = b"0".ljust(236) + b"1".ljust(8) + b"1.0".ljust(8) + b"2".ljust(4)
    path.write_bytes(fixed + b"short")  # declares 2 signals, no signal block
    with pytest.raises(ValueError, match="truncated EDF signal headers"):
        _parse_header(path)


def test_read_digital_recovers_raw_and_matches_physical(tmp_path: Path) -> None:
    """Raw digital samples rescale exactly to physical values."""
    channel = np.linspace(-70.0, 70.0, 300)
    path = _write_edf(tmp_path / "d.edf", [channel], [100], 3)
    with EdfReader(path) as reader:
        digital = reader.read_digital(0, start=50, count=120)
        assert digital.dtype == np.int16
        header = reader.header.signals[0]
        recon = header.physical_min + (digital.astype(float) - header.digital_min) * header.gain
        assert np.allclose(recon, reader.read_physical(0, start=50, count=120))


def test_read_digital_zero_count(tmp_path: Path) -> None:
    """Zero-length digital reads return an empty int16 array."""
    path = _write_edf(tmp_path / "dz.edf", [np.zeros(100)], [100], 1)
    with EdfReader(path) as reader:
        out = reader.read_digital(0, start=5, count=0)
    assert out.shape == (0,)
    assert out.dtype == np.int16


def test_channel_bounds_and_malformed_headers_rejected(tmp_path: Path) -> None:
    """Reject invalid channel indices, boolean bounds, malformed headers, and truncated data."""
    two_path = _write_edf(tmp_path / "two.edf", [np.zeros(8), np.ones(8)], [4, 4], 2)
    with EdfReader(two_path) as reader:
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
            reader.read_digital(-1)
        with pytest.raises(ValueError, match="signal index"):
            reader.read_digital(2)
        with pytest.raises(ValueError, match="signal index"):
            reader.read_digital(False)
        with pytest.raises(ValueError, match="integers, not booleans"):
            reader.read_physical(0, start=True, count=1)
        with pytest.raises(ValueError, match="integers, not booleans"):
            reader.read_physical(0, start=0, count=False)
        with pytest.raises(ValueError, match="integers, not booleans"):
            reader.read_digital(0, start=True, count=1)
        with pytest.raises(ValueError, match="integers, not booleans"):
            reader.read_digital(0, start=0, count=False)

    base_bytes = _write_edf(tmp_path / "base.edf", [np.zeros(4)], [4], 1).read_bytes()

    bad_hdr = bytearray(base_bytes)
    bad_hdr[184:192] = b"256     "
    bad_hdr_path = tmp_path / "bad_hdr.edf"
    bad_hdr_path.write_bytes(bytes(bad_hdr))
    with pytest.raises(ValueError, match="header_bytes"):
        _parse_header(bad_hdr_path)

    neg_rec = bytearray(base_bytes)
    neg_rec[236:244] = b"-1      "
    neg_rec_path = tmp_path / "neg_rec.edf"
    neg_rec_path.write_bytes(bytes(neg_rec))
    with pytest.raises(ValueError, match="record count"):
        _parse_header(neg_rec_path)

    zero_dur = bytearray(base_bytes)
    zero_dur[244:252] = b"0       "
    zero_dur_path = tmp_path / "zero_dur.edf"
    zero_dur_path.write_bytes(bytes(zero_dur))
    with pytest.raises(ValueError, match="record duration"):
        _parse_header(zero_dur_path)

    nan_dur = bytearray(base_bytes)
    nan_dur[244:252] = b"nan     "
    nan_dur_path = tmp_path / "nan_dur.edf"
    nan_dur_path.write_bytes(bytes(nan_dur))
    with pytest.raises(ValueError, match="record duration"):
        _parse_header(nan_dur_path)

    zero_spr = bytearray(base_bytes)
    zero_spr[472:480] = b"0       "
    zero_spr_path = tmp_path / "zero_spr.edf"
    zero_spr_path.write_bytes(bytes(zero_spr))
    with pytest.raises(ValueError, match="samples per record"):
        _parse_header(zero_spr_path)

    nan_pmin = bytearray(base_bytes)
    nan_pmin[360:368] = b"nan     "
    nan_pmin_path = tmp_path / "nan_pmin.edf"
    nan_pmin_path.write_bytes(bytes(nan_pmin))
    with pytest.raises(ValueError, match="non-finite physical range"):
        _parse_header(nan_pmin_path)

    inf_pmax = bytearray(base_bytes)
    inf_pmax[368:376] = b"inf     "
    inf_pmax_path = tmp_path / "inf_pmax.edf"
    inf_pmax_path.write_bytes(bytes(inf_pmax))
    with pytest.raises(ValueError, match="non-finite physical range"):
        _parse_header(inf_pmax_path)

    trunc_path = tmp_path / "trunc_data.edf"
    trunc_path.write_bytes(base_bytes[:-2])
    with pytest.raises(ValueError, match="file size"):
        EdfReader(trunc_path)

    empty_path = _write_edf(tmp_path / "empty_records.edf", [np.zeros(0)], [4], 0)
    with EdfReader(empty_path) as empty_reader:
        assert empty_reader.n_samples(0) == 0
        assert empty_reader.read_physical(0).shape == (0,)
        assert empty_reader.read_digital(0).shape == (0,)
