# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Computed Ephemeris Records
"""Typed position records retain actual solver output without invented axes."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from fluctara.cosmic import ephemeris as eph
from fluctara.cosmic.astrology import Planet, position_series
from fluctara.cosmic.ephemeris_records import position_records
from fluctara.cosmic.provenance import (
    CoordinateKind,
    CosmicCoordinate,
    ReferenceFrame,
    UncertaintyStatus,
    get_cosmic_record_store,
)


def test_actual_approximate_series_becomes_stable_longitude_only_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real solver series yields stable IDs and the matching per-body longitudes."""
    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    moment = datetime(2026, 3, 21, 12, tzinfo=UTC)
    series = position_series([moment])
    first = position_records(
        moment, series.positions[0], series.source, series.kernel, series.extrapolated
    )
    second = position_records(
        moment, series.positions[0], series.source, series.kernel, series.extrapolated
    )
    assert len(first) == len(Planet)
    assert first[Planet.MOON].record_id == second[Planet.MOON].record_id
    source_store = get_cosmic_record_store()
    for planet, record in first.items():
        coordinate = record.coordinates[0]
        assert coordinate.longitude_degrees == series.positions[0][planet].longitude
        assert coordinate.latitude_degrees is None
        assert coordinate.uncertainty_status is UncertaintyStatus.UNKNOWN
        assert record.astronomical_data is not None
        assert record.astronomical_data["observer"] == "earth_geocentre"
        source = source_store.get_source(record.source_id)
        assert source is not None and source.layer == record.layer
        assert (
            record.transformations[0].output_frame
            is ReferenceFrame.GEOCENTRIC_APPARENT_ECLIPTIC_OF_DATE
        )
    assert (
        first[Planet.MOON].transformations[0].input_frame
        is ReferenceFrame.GEOCENTRIC_MEAN_ECLIPTIC_OF_DATE
    )
    assert (
        first[Planet.SUN].transformations[0].input_frame
        is ReferenceFrame.HELIOCENTRIC_MEAN_ECLIPTIC_J2000
    )


def test_longitude_only_coordinate_refuses_invented_latitude() -> None:
    """The provenance model cannot carry a fabricated latitude on this solver path."""
    with pytest.raises(ValidationError, match="longitude-only coordinates cannot invent"):
        CosmicCoordinate(
            frame=ReferenceFrame.GEOCENTRIC_APPARENT_ECLIPTIC_OF_DATE,
            kind=CoordinateKind.ECLIPTIC_LONGITUDE,
            epoch="2026-03-21T12:00:00+00:00",
            longitude_degrees=12.0,
            latitude_degrees=0.0,
            uncertainty_status=UncertaintyStatus.UNKNOWN,
        )


def test_position_records_refuse_a_naive_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A caller cannot silently assign the workstation timezone to a source epoch."""
    monkeypatch.setattr(eph, "spk_ephemeris", lambda: None)
    aware = datetime(2026, 3, 21, 12, tzinfo=UTC)
    series = position_series([aware])
    with pytest.raises(ValueError, match="offset-qualified"):
        position_records(
            aware.replace(tzinfo=None),
            series.positions[0],
            series.source,
            series.kernel,
            series.extrapolated,
        )
