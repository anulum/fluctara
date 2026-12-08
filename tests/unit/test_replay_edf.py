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
from typing import Any

import numpy as np
import pytest

from fluctara.replay.edf import EdfReader, EdfSignalHeader, _parse_header
from tests.unit._edf_fixture import DIG as _DIG
from tests.unit._edf_fixture import PHYS as _PHYS
from tests.unit._edf_fixture import write_edf as _write_edf


def test_header_fields(tmp_path: Path) -> None:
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
    t = np.arange(512)
    channel = 40.0 * np.sin(2 * np.pi * 10 * t / 256.0)
    path = _write_edf(tmp_path / "sine.edf", [channel], [256], 2)
    with EdfReader(path) as reader:
        recovered = reader.read_physical(0)
    quantum = (_PHYS[1] - _PHYS[0]) / (_DIG[1] - _DIG[0])
    assert np.max(np.abs(recovered - channel)) <= quantum


def test_window_matches_full_slice(tmp_path: Path) -> None:
    channel = np.linspace(-80.0, 80.0, 512)
    path = _write_edf(tmp_path / "ramp.edf", [channel], [256], 2)
    with EdfReader(path) as reader:
        full = reader.read_physical(0)
        window = reader.read_physical(0, start=100, count=120)
        assert np.allclose(window, full[100:220])


def test_cross_record_window(tmp_path: Path) -> None:
    channel = np.linspace(0.0, 99.0, 300)
    path = _write_edf(tmp_path / "x.edf", [channel], [100], 3)
    with EdfReader(path) as reader:
        # window straddles record boundaries at 100 and 200
        window = reader.read_physical(0, start=90, count=120)
        full = reader.read_physical(0)
        assert np.allclose(window, full[90:210])


def test_count_none_reads_to_end(tmp_path: Path) -> None:
    channel = np.linspace(-10.0, 10.0, 200)
    path = _write_edf(tmp_path / "e.edf", [channel], [100], 2)
    with EdfReader(path) as reader:
        assert len(reader.read_physical(0, start=50)) == 150


def test_zero_count_is_empty(tmp_path: Path) -> None:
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
    channel = np.zeros(100)
    path = _write_edf(tmp_path / "r.edf", [channel], [100], 1)
    with EdfReader(path) as reader, pytest.raises(ValueError, match="out of range"):
        reader.read_physical(0, start=start, count=count)


def test_heterogeneous_sample_rates(tmp_path: Path) -> None:
    fast = np.linspace(0.0, 40.0, 8)  # spr 4, 2 records
    slow = np.linspace(-40.0, 0.0, 4)  # spr 2, 2 records
    path = _write_edf(tmp_path / "h.edf", [fast, slow], [4, 2], 2)
    with EdfReader(path) as reader:
        assert reader.sample_rate(0) == 4.0
        assert reader.sample_rate(1) == 2.0
        assert np.allclose(reader.read_physical(0), fast, atol=0.1)
        assert np.allclose(reader.read_physical(1), slow, atol=0.1)


def test_gain_normal_and_degenerate() -> None:
    normal = EdfSignalHeader("x", "uV", -1.0, 1.0, -10, 10, 4, "", "")
    assert normal.gain == pytest.approx(0.1)
    degenerate = EdfSignalHeader("x", "uV", -1.0, 1.0, 5, 5, 4, "", "")
    assert degenerate.gain == 0.0


def test_close_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated public closes release the actual memory map without retaining its owner."""
    original = np.memmap
    mappings: list[weakref.ReferenceType[np.memmap[Any, Any]]] = []

    def observe_mapping(*args: Any, **kwargs: Any) -> np.memmap[Any, Any]:
        """Observe the real allocated map without replacing its bytes or holding it alive."""
        mapping = original(*args, **kwargs)
        mappings.append(weakref.ref(mapping))
        return mapping

    monkeypatch.setattr(np, "memmap", observe_mapping)
    channel = np.zeros(100)
    path = _write_edf(tmp_path / "c.edf", [channel], [100], 1)
    reader = EdfReader(path)
    try:
        assert len(mappings) == 1
        assert mappings[0]() is not None
        reader.close()
        gc.collect()
        assert mappings[0]() is None
        reader.close()
        assert mappings[0]() is None
    finally:
        reader.close()


def test_bdf_rejected(tmp_path: Path) -> None:
    channel = np.zeros(100)
    path = _write_edf(tmp_path / "b.edf", [channel], [100], 1)
    raw = bytearray(path.read_bytes())
    raw[0] = 0xFF  # BDF marker
    path.write_bytes(bytes(raw))
    with pytest.raises(NotImplementedError, match="BDF"):
        EdfReader(path)


def test_truncated_fixed_header(tmp_path: Path) -> None:
    path = tmp_path / "t.edf"
    path.write_bytes(b"0" * 100)
    with pytest.raises(ValueError, match="truncated EDF fixed header"):
        _parse_header(path)


def test_zero_signals_rejected(tmp_path: Path) -> None:
    path = tmp_path / "n.edf"
    fixed = b"0".ljust(236) + b"1".ljust(8) + b"1.0".ljust(8) + b"0".ljust(4)
    path.write_bytes(fixed)
    with pytest.raises(ValueError, match="declares 0 signals"):
        _parse_header(path)


def test_truncated_signal_headers(tmp_path: Path) -> None:
    path = tmp_path / "s.edf"
    fixed = b"0".ljust(236) + b"1".ljust(8) + b"1.0".ljust(8) + b"2".ljust(4)
    path.write_bytes(fixed + b"short")  # declares 2 signals, no signal block
    with pytest.raises(ValueError, match="truncated EDF signal headers"):
        _parse_header(path)


def test_read_digital_recovers_raw_and_matches_physical(tmp_path: Path) -> None:
    channel = np.linspace(-70.0, 70.0, 300)
    path = _write_edf(tmp_path / "d.edf", [channel], [100], 3)
    with EdfReader(path) as reader:
        digital = reader.read_digital(0, start=50, count=120)
        assert digital.dtype == np.int16
        header = reader.header.signals[0]
        recon = header.physical_min + (digital.astype(float) - header.digital_min) * header.gain
        assert np.allclose(recon, reader.read_physical(0, start=50, count=120))


def test_read_digital_zero_count(tmp_path: Path) -> None:
    path = _write_edf(tmp_path / "dz.edf", [np.zeros(100)], [100], 1)
    with EdfReader(path) as reader:
        out = reader.read_digital(0, start=5, count=0)
    assert out.shape == (0,)
    assert out.dtype == np.int16
