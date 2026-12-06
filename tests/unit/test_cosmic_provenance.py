# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Provenance
"""Unit tests for cosmic provenance, layer separation, and coordinate pathologies."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from fluctara.cosmic.catalogue import ALL_BODIES
from fluctara.cosmic.provenance import (
    COSMIC_RECORD_SCHEMA_ID,
    AvailabilityStatus,
    CacheStatus,
    CoordinateKind,
    CosmicCoordinate,
    CosmicDataLayer,
    CosmicRecord,
    CosmicRecordStore,
    CosmicSource,
    CosmicSourceKind,
    CosmicTimeContext,
    FreshnessContext,
    ObserverContext,
    ProvenanceStatus,
    ReferenceFrame,
    TimeScale,
    UncertaintyStatus,
    build_cosmic_record_store,
    cosmic_schema_bundle,
)


def _freshness() -> FreshnessContext:
    return FreshnessContext(
        generated_at=datetime(2026, 7, 30, tzinfo=UTC),
        cache_status=CacheStatus.IMMUTABLE_SNAPSHOT,
        availability=AvailabilityStatus.CACHED_OFFLINE,
        offline_available=True,
    )


def test_catalogue_and_speculative_layers_are_distinct() -> None:
    store = build_cosmic_record_store([ALL_BODIES["sirius"]])
    physical = store.get_record("catalogue:sirius:j2000")
    mapping = store.get_record("mapping:sirius:frequency:v1")
    assert physical is not None and mapping is not None
    assert physical.layer == CosmicDataLayer.ASTRONOMICAL_CATALOGUE
    assert physical.astronomical_data is not None
    assert "frequency_hz" not in physical.astronomical_data
    assert physical.interpretive_data is None
    assert mapping.layer == CosmicDataLayer.SPECULATIVE_MAPPING
    assert mapping.coordinates == ()
    assert mapping.interpretive_data == {
        "name": "Sirius (Alpha Canis Majoris)",
        "mapping_kind": "audio_design_frequency",
        "frequency_hz": 50.0,
        "measured_celestial_emission": False,
        "validated_entrainment_effect": False,
    }


def test_catalogue_record_exposes_frame_epoch_transform_and_unknown_uncertainty() -> None:
    record = build_cosmic_record_store([ALL_BODIES["sirius"]]).get_record("catalogue:sirius:j2000")
    assert record is not None
    assert [coord.frame for coord in record.coordinates] == [
        ReferenceFrame.FK5_J2000,
        ReferenceFrame.MEAN_ECLIPTIC_J2000,
    ]
    assert all(coord.epoch == "J2000.0" for coord in record.coordinates)
    assert all(
        coord.uncertainty_status == UncertaintyStatus.UNKNOWN for coord in record.coordinates
    )
    assert record.transformations[0].input_frame == ReferenceFrame.FK5_J2000
    assert record.transformations[0].output_frame == ReferenceFrame.MEAN_ECLIPTIC_J2000


def test_cultural_properties_do_not_leak_into_astronomical_data() -> None:
    store = build_cosmic_record_store([ALL_BODIES["aldebaran"]])
    physical = store.get_record("catalogue:aldebaran:j2000")
    culture = store.get_record("culture:aldebaran:v1")
    assert physical is not None and culture is not None
    assert physical.astronomical_data is not None
    assert physical.astronomical_data["catalogue_properties"] == {}
    assert culture.interpretive_data is not None
    assert culture.interpretive_data["annotations"] == {
        "royal_star": True,
        "watcher": "East",
        "nature": ["Mars"],
    }


def test_store_rejects_source_record_layer_mismatch() -> None:
    source = CosmicSource(
        source_id="test.catalogue",
        layer=CosmicDataLayer.ASTRONOMICAL_CATALOGUE,
        kind=CosmicSourceKind.CATALOGUE,
        label="Test catalogue",
        version="1",
        licence="unknown",
        attribution="test",
        provenance_status=ProvenanceStatus.UNVERIFIED,
        offline_snapshot=True,
    )
    record = CosmicRecord(
        record_id="test.mapping",
        subject_id="test",
        layer=CosmicDataLayer.SPECULATIVE_MAPPING,
        source_id=source.source_id,
        time=CosmicTimeContext(epoch="not_applicable", time_scale=TimeScale.NOT_APPLICABLE),
        interpretive_data={"mapping_kind": "test"},
        freshness=_freshness(),
        provenance_note="test only",
    )
    with pytest.raises(ValueError, match="layer mismatch"):
        CosmicRecordStore([source], [record])


def test_interpretive_record_rejects_coordinates() -> None:
    with pytest.raises(ValidationError, match="cannot carry astronomical coordinates"):
        CosmicRecord(
            record_id="test.interpretation",
            subject_id="test",
            layer=CosmicDataLayer.CULTURAL_INTERPRETATION,
            source_id="test.culture",
            time=CosmicTimeContext(epoch="not_applicable", time_scale=TimeScale.NOT_APPLICABLE),
            coordinates=(
                CosmicCoordinate(
                    frame=ReferenceFrame.FK5_J2000,
                    kind=CoordinateKind.EQUATORIAL,
                    epoch="J2000.0",
                    right_ascension_hours=1.0,
                    declination_degrees=2.0,
                    uncertainty_status=UncertaintyStatus.UNKNOWN,
                ),
            ),
            interpretive_data={"tradition": "test"},
            freshness=_freshness(),
            provenance_note="test only",
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("right_ascension_hours", 24.0),
        ("right_ascension_hours", -0.001),
        ("declination_degrees", 90.001),
        ("declination_degrees", float("nan")),
    ],
)
def test_equatorial_coordinate_rejects_wrap_bounds_and_nonfinite(field: str, value: float) -> None:
    position = {"right_ascension_hours": 0.0, "declination_degrees": 0.0, field: value}
    with pytest.raises(ValidationError):
        CosmicCoordinate(
            frame=ReferenceFrame.FK5_J2000,
            kind=CoordinateKind.EQUATORIAL,
            epoch="J2000.0",
            uncertainty_status=UncertaintyStatus.UNKNOWN,
            right_ascension_hours=position["right_ascension_hours"],
            declination_degrees=position["declination_degrees"],
        )


@pytest.mark.parametrize("longitude", [-0.001, 360.0, float("inf")])
def test_longitude_rejects_noncanonical_wrap_and_nonfinite(longitude: float) -> None:
    with pytest.raises(ValidationError):
        CosmicCoordinate(
            frame=ReferenceFrame.MEAN_ECLIPTIC_J2000,
            kind=CoordinateKind.LONGITUDE_LATITUDE,
            epoch="J2000.0",
            longitude_degrees=longitude,
            latitude_degrees=0.0,
            uncertainty_status=UncertaintyStatus.UNKNOWN,
        )


def test_topocentric_coordinate_requires_valid_observer() -> None:
    with pytest.raises(ValidationError, match="require an observer"):
        CosmicCoordinate(
            frame=ReferenceFrame.TOPOCENTRIC_APPARENT,
            kind=CoordinateKind.LONGITUDE_LATITUDE,
            epoch="2026-07-30T00:00:00Z",
            longitude_degrees=0.0,
            latitude_degrees=0.0,
            uncertainty_status=UncertaintyStatus.UNKNOWN,
        )
    coordinate = CosmicCoordinate(
        frame=ReferenceFrame.TOPOCENTRIC_APPARENT,
        kind=CoordinateKind.LONGITUDE_LATITUDE,
        epoch="2026-07-30T00:00:00Z",
        longitude_degrees=359.999,
        latitude_degrees=90.0,
        observer=ObserverContext(
            latitude_degrees=-90.0, longitude_degrees=180.0, elevation_metres=-430.0
        ),
        uncertainty_status=UncertaintyStatus.KNOWN,
        uncertainty_arcsec=0.0,
    )
    assert coordinate.observer is not None
    assert coordinate.observer.longitude_degrees == 180.0


def test_naive_time_rejected_and_offset_normalised_to_utc() -> None:
    with pytest.raises(ValidationError, match="explicit UTC offset"):
        CosmicTimeContext(
            epoch="observation", time_scale=TimeScale.UTC, observed_at=datetime(2026, 7, 30)
        )
    context = CosmicTimeContext(
        epoch="observation",
        time_scale=TimeScale.UTC,
        observed_at=datetime(2026, 7, 30, 2, tzinfo=timezone(timedelta(hours=2))),
    )
    assert context.observed_at == datetime(2026, 7, 30, tzinfo=UTC)


def test_leap_second_string_and_inverted_time_range_are_rejected() -> None:
    with pytest.raises(ValidationError):
        CosmicTimeContext.model_validate(
            {
                "epoch": "observation",
                "time_scale": "utc",
                "observed_at": "2016-12-31T23:59:60Z",
            }
        )
    with pytest.raises(ValidationError, match="cannot precede"):
        CosmicTimeContext(
            epoch="observation",
            time_scale=TimeScale.UTC,
            valid_from=datetime(2026, 7, 31, tzinfo=UTC),
            valid_until=datetime(2026, 7, 30, tzinfo=UTC),
        )


def test_ephemeris_requires_observation_time() -> None:
    with pytest.raises(ValidationError, match="require an observation instant"):
        CosmicRecord(
            record_id="ephemeris:test",
            subject_id="test",
            layer=CosmicDataLayer.COMPUTED_EPHEMERIS,
            source_id="test.ephemeris",
            time=CosmicTimeContext(epoch="of_date", time_scale=TimeScale.TDB),
            astronomical_data={"name": "test"},
            freshness=_freshness(),
            provenance_note="test only",
        )


def test_freshness_rejects_inverted_window_and_reports_stale_boundary() -> None:
    generated = datetime(2026, 7, 30, tzinfo=UTC)
    with pytest.raises(ValidationError, match="cannot precede"):
        FreshnessContext(
            generated_at=generated,
            valid_until=generated - timedelta(seconds=1),
            cache_status=CacheStatus.FRESH,
            availability=AvailabilityStatus.AVAILABLE,
            offline_available=False,
        )
    freshness = FreshnessContext(
        generated_at=generated,
        valid_until=generated + timedelta(hours=1),
        cache_status=CacheStatus.FRESH,
        availability=AvailabilityStatus.AVAILABLE,
        offline_available=False,
    )
    assert not freshness.is_stale_at(generated + timedelta(hours=1))
    assert freshness.is_stale_at(generated + timedelta(hours=1, microseconds=1))


def test_unavailable_and_simulated_states_fail_closed() -> None:
    with pytest.raises(ValidationError, match="explanatory reason"):
        FreshnessContext(
            generated_at=datetime(2026, 7, 30, tzinfo=UTC),
            cache_status=CacheStatus.IMMUTABLE_SNAPSHOT,
            availability=AvailabilityStatus.UNAVAILABLE,
            offline_available=False,
        )
    source = CosmicSource(
        source_id="test.simulator",
        layer=CosmicDataLayer.SYNTHETIC,
        kind=CosmicSourceKind.SIMULATOR,
        label="Test simulator",
        version="1",
        licence="AGPL-3.0-or-later",
        attribution="test",
        provenance_status=ProvenanceStatus.DECLARED,
        offline_snapshot=True,
    )
    simulated = CosmicRecord(
        record_id="synthetic:test",
        subject_id="test",
        layer=CosmicDataLayer.SYNTHETIC,
        source_id=source.source_id,
        time=CosmicTimeContext(epoch="simulation", time_scale=TimeScale.UTC),
        astronomical_data={"value": 1.0},
        freshness=FreshnessContext(
            generated_at=datetime(2026, 7, 30, tzinfo=UTC),
            cache_status=CacheStatus.IMMUTABLE_SNAPSHOT,
            availability=AvailabilityStatus.SIMULATED,
            offline_available=True,
            availability_reason="Deterministic fixture, not an observation.",
        ),
        provenance_note="Synthetic fixture.",
    )
    assert CosmicRecordStore([source], [simulated]).get_record(simulated.record_id) is not None
    with pytest.raises(ValidationError, match="reserved for synthetic"):
        CosmicRecord.model_validate(
            simulated.model_dump() | {"layer": CosmicDataLayer.ASTRONOMICAL_CATALOGUE}
        )


def test_user_annotation_and_speculative_hypothesis_are_interpretive_only() -> None:
    for layer in (CosmicDataLayer.USER_ANNOTATION, CosmicDataLayer.SPECULATIVE_HYPOTHESIS):
        kind = (
            CosmicSourceKind.USER
            if layer == CosmicDataLayer.USER_ANNOTATION
            else CosmicSourceKind.SPECULATIVE_DESIGN
        )
        source = CosmicSource(
            source_id=f"test.{layer.value}",
            layer=layer,
            kind=kind,
            label="Test source",
            version="1",
            licence="private-user-content" if kind == CosmicSourceKind.USER else "AGPL",
            attribution="test",
            provenance_status=ProvenanceStatus.DECLARED,
            offline_snapshot=True,
        )
        record = CosmicRecord(
            record_id=f"record:{layer.value}",
            subject_id="sirius",
            layer=layer,
            source_id=source.source_id,
            time=CosmicTimeContext(epoch="not_applicable", time_scale=TimeScale.NOT_APPLICABLE),
            interpretive_data={"text": "test"},
            freshness=_freshness(),
            provenance_note="Interpretive fixture.",
        )
        assert CosmicRecordStore([source], [record]).get_record(record.record_id) is not None


def test_schema_bundle_is_versioned_and_contains_layer_firewall_fields() -> None:
    bundle = cosmic_schema_bundle()
    assert bundle["record_schema_id"] == COSMIC_RECORD_SCHEMA_ID
    properties = bundle["record"]["properties"]
    assert "astronomical_data" in properties
    assert "interpretive_data" in properties


def test_store_returns_deep_copies() -> None:
    store = build_cosmic_record_store([ALL_BODIES["sirius"]])
    first = store.get_record("catalogue:sirius:j2000")
    second = store.get_record("catalogue:sirius:j2000")
    assert first is not None and second is not None
    assert first is not second
    assert first.astronomical_data is not second.astronomical_data
