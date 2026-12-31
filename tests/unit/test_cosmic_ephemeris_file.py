# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The JPL file that an operator installs
"""Real excerpts of two JPL files serve, and a file that cannot be used never passes unnoticed."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fluctara.cosmic import ephemeris as eph
from tests.ephemeris_support import DE421, DE440S, ephemeris_settings

_MOMENTS = [datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=days) for days in (0, 30, 90)]


def test_a_file_without_the_centre_of_mars_serves_every_body() -> None:
    """DE440s holds the barycentre of Mars only, a few centimetres from its centre."""
    newer, older = eph.SpkEphemeris(DE440S), eph.SpkEphemeris(DE421)
    jds = [eph.julian_day_ut(moment) for moment in _MOMENTS]
    for new, old in zip(newer.states(jds), older.states(jds), strict=True):
        for body in eph.SPK_BODIES:
            difference = (new[body].longitude - old[body].longitude + 180.0) % 360.0 - 180.0
            assert abs(difference) * 3600.0 < 0.3, body


def test_a_server_without_a_file_is_not_an_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing is named and nothing is installed: the approximate model serves in silence."""
    with ephemeris_settings(**{eph.EPHEMERIS_CACHE_ENV: str(tmp_path)}):
        assert eph.spk_file_state() is eph.SpkFileState.ABSENT
    assert caplog.records == []


def test_a_named_file_that_is_missing_is_an_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Nobody names a file in the settings and wants the approximate model instead."""
    with ephemeris_settings(**{eph.EPHEMERIS_PATH_ENV: str(tmp_path / "de440s.bsp")}):
        assert eph.spk_file_state() is eph.SpkFileState.UNUSABLE
        assert eph.spk_file_state() is eph.SpkFileState.UNUSABLE
    assert [record.levelno for record in caplog.records] == [logging.ERROR]


def test_a_damaged_file_in_the_usual_folder_is_an_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file that lies in its place and cannot be read is no missing file."""
    (tmp_path / eph.DEFAULT_EPHEMERIS_FILE).write_bytes(b"not a kernel" * 100)
    with ephemeris_settings(**{eph.EPHEMERIS_CACHE_ENV: str(tmp_path)}):
        assert eph.spk_file_state() is eph.SpkFileState.UNUSABLE
    assert "unusable" in caplog.text


def test_only_the_file_with_the_configured_digest_serves(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The SHA-256 may stand in capitals; another one keeps the file from serving."""
    digest = hashlib.sha256(DE440S.read_bytes()).hexdigest()
    named = {eph.EPHEMERIS_PATH_ENV: str(DE440S)}
    with ephemeris_settings(**named, **{eph.EPHEMERIS_SHA256_ENV: digest.upper()}):
        series = eph.body_states(_MOMENTS)
        assert (series.source, series.kernel) == (eph.EphemerisSource.JPL_SPK, DE440S.name)
        assert eph.spk_file_state() is eph.SpkFileState.IN_USE
    with ephemeris_settings(**named, **{eph.EPHEMERIS_SHA256_ENV: "0" * 64}):
        assert eph.body_states(_MOMENTS).source is eph.EphemerisSource.APPROXIMATE
        assert eph.spk_file_state() is eph.SpkFileState.UNUSABLE
    assert digest in caplog.text
