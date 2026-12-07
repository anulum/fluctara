# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal of the cosmic provenance contracts and store
"""Each cosmic provenance rule refuses one precise mutation of a valid record.

Sources match their layer, coordinates carry exactly their kind's axes and the
observer and uncertainty they need, transformations change frame, freshness states
agree, records respect the layer firewall, and the store refuses duplicates and
orphans while listing copies by layer and subject.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.cosmic.catalogue import ALL_BODIES
from fluctara.cosmic.provenance import (
    _INTERPRETIVE_LAYERS,
    _PHYSICAL_LAYERS,
    CosmicCoordinate,
    CosmicDataLayer,
    CosmicRecord,
    CosmicRecordStore,
    CosmicSource,
    FreshnessContext,
    TransformationStep,
    build_cosmic_record_store,
    get_cosmic_record_store,
)

GENERATED = datetime(2026, 7, 30, tzinfo=UTC)
SOURCE: dict[str, Any] = {
    "source_id": "test.catalogue",
    "layer": "astronomical_catalogue",
    "kind": "catalogue",
    "label": "Test catalogue",
    "version": "1",
    "licence": "AGPL-3.0-or-later",
    "attribution": "test",
    "provenance_status": "declared",
    "offline_snapshot": True,
}
EQUATORIAL: dict[str, Any] = {
    "frame": "fk5_j2000",
    "kind": "equatorial",
    "epoch": "J2000.0",
    "right_ascension_hours": 5.5,
    "declination_degrees": 7.4,
    "uncertainty_status": "unknown",
}
ECLIPTIC: dict[str, Any] = {
    "frame": "mean_ecliptic_j2000",
    "kind": "longitude_latitude",
    "epoch": "J2000.0",
    "longitude_degrees": 120.0,
    "latitude_degrees": 1.5,
    "uncertainty_status": "unknown",
}
FRESHNESS: dict[str, Any] = {
    "generated_at": GENERATED.isoformat(),
    "cache_status": "immutable_snapshot",
    "availability": "cached_offline",
    "offline_available": True,
}
RECORD: dict[str, Any] = {
    "record_id": "catalogue:test",
    "subject_id": "test",
    "layer": "astronomical_catalogue",
    "source_id": "test.catalogue",
    "time": {"epoch": "J2000.0", "time_scale": "tt"},
    "coordinates": [EQUATORIAL],
    "astronomical_data": {"magnitude": 0.5},
    "freshness": FRESHNESS,
    "provenance_note": "Test catalogue entry.",
}


def test_the_valid_shapes_parse() -> None:
    """The source, both coordinate kinds, the freshness and the record are valid as given."""
    CosmicSource.model_validate(SOURCE)
    CosmicCoordinate.model_validate(EQUATORIAL)
    CosmicCoordinate.model_validate(ECLIPTIC)
    FreshnessContext.model_validate(FRESHNESS)
    CosmicRecord.model_validate(RECORD)


def test_a_source_kind_must_represent_its_layer() -> None:
    """A simulator cannot be the source of a catalogue layer."""
    with pytest.raises(ValidationError, match="cannot represent layer"):
        CosmicSource.model_validate({**SOURCE, "kind": "simulator"})


@pytest.mark.parametrize(
    ("base", "mutation", "message"),
    [
        (EQUATORIAL, {"declination_degrees": None}, "require right ascension and declination"),
        (EQUATORIAL, {"longitude_degrees": 10.0}, "cannot carry longitude/latitude axes"),
        (ECLIPTIC, {"latitude_degrees": None}, "require both angular axes"),
        (ECLIPTIC, {"right_ascension_hours": 1.0}, "cannot carry equatorial axes"),
        (
            ECLIPTIC,
            {"kind": "ecliptic_longitude", "latitude_degrees": None},
            "require an apparent geocentric frame",
        ),
        (
            ECLIPTIC,
            {"kind": "ecliptic_longitude", "frame": "geocentric_apparent_ecliptic_of_date"},
            "cannot invent other angular axes",
        ),
        (
            EQUATORIAL,
            {"observer": {"latitude_degrees": 47.1, "longitude_degrees": 9.5}},
            "only valid for topocentric coordinates",
        ),
        (EQUATORIAL, {"uncertainty_status": "known"}, "required exactly when status is known"),
        (EQUATORIAL, {"uncertainty_arcsec": 0.5}, "required exactly when status is known"),
    ],
)
def test_coordinates_carry_exactly_their_axes_observer_and_uncertainty(
    base: dict[str, Any], mutation: dict[str, Any], message: str
) -> None:
    """Each coordinate rule refuses one mutation with its own message."""
    with pytest.raises(ValidationError, match=message):
        CosmicCoordinate.model_validate({**base, **mutation})


def test_an_apparent_longitude_and_a_known_uncertainty_parse() -> None:
    """A longitude of date in the apparent frame, and a known uncertainty with its value, pass."""
    longitude = CosmicCoordinate.model_validate(
        {
            **ECLIPTIC,
            "kind": "ecliptic_longitude",
            "frame": "geocentric_apparent_ecliptic_of_date",
            "latitude_degrees": None,
            "uncertainty_status": "known",
            "uncertainty_arcsec": 1.0,
        }
    )
    assert longitude.uncertainty_arcsec == 1.0


def test_a_transformation_must_change_frame() -> None:
    """A step whose input and output frames are the same is refused."""
    step = {"algorithm": "precession", "version": "1", "input_frame": "fk5_j2000"}
    with pytest.raises(ValidationError, match="must change reference frame"):
        TransformationStep.model_validate({**step, "output_frame": "fk5_j2000"})
    assert TransformationStep.model_validate({**step, "output_frame": "mean_ecliptic_j2000"})


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ({"cache_status": "fresh"}, "fresh cache entries require valid_until"),
        ({"cache_status": "stale"}, "stale cache status requires stale availability"),
        ({"offline_available": False}, "cached-offline records must be available offline"),
        ({"fallback_used": True}, "fallback_reason is required exactly when fallback_used"),
        ({"fallback_reason": "primary down"}, "fallback_reason is required exactly when"),
    ],
)
def test_freshness_states_must_agree(mutation: dict[str, Any], message: str) -> None:
    """Fresh needs an expiry, stale needs stale availability, offline needs the snapshot."""
    with pytest.raises(ValidationError, match=message):
        FreshnessContext.model_validate({**FRESHNESS, **mutation})


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (
            {"interpretive_data": {"tradition": "test"}},
            "physical layers require only astronomical_data",
        ),
        ({"astronomical_data": None}, "physical layers require only astronomical_data"),
        (
            {
                "layer": "cultural_interpretation",
                "coordinates": [],
                "astronomical_data": {"magnitude": 0.5},
                "interpretive_data": {"tradition": "test"},
            },
            "interpretive layers require only interpretive_data",
        ),
        (
            {
                "layer": "computed_ephemeris",
                "freshness": {**FRESHNESS},
            },
            "require an observation instant",
        ),
        (
            {
                "freshness": {
                    **FRESHNESS,
                    "availability": "unavailable",
                    "offline_available": False,
                    "availability_reason": "Source offline.",
                }
            },
            "unavailable records cannot carry coordinates",
        ),
    ],
)
def test_records_respect_the_layer_firewall(mutation: dict[str, Any], message: str) -> None:
    """Each firewall rule refuses one mutation of the catalogue record."""
    with pytest.raises(ValidationError, match=message):
        CosmicRecord.model_validate({**RECORD, **mutation})


def test_the_store_refuses_duplicates_and_orphans() -> None:
    """A repeated source or record, and a record naming no known source, are refused."""
    source = CosmicSource.model_validate(SOURCE)
    record = CosmicRecord.model_validate(RECORD)
    with pytest.raises(ValueError, match="duplicate cosmic source: test.catalogue"):
        CosmicRecordStore([source, source], [])
    with pytest.raises(ValueError, match="duplicate cosmic record: catalogue:test"):
        CosmicRecordStore([source], [record, record])
    with pytest.raises(ValueError, match="unknown source for record catalogue:test"):
        CosmicRecordStore([], [record])
    other_layer = CosmicSource.model_validate(
        {**SOURCE, "layer": "computed_ephemeris", "kind": "ephemeris"}
    )
    with pytest.raises(ValueError, match="source/record layer mismatch for catalogue:test"):
        CosmicRecordStore([other_layer], [record])


def test_the_process_store_lists_copies_by_layer_and_subject() -> None:
    """The process store, built once, filters by layer and subject and maps a subject's layers."""
    store = get_cosmic_record_store()
    assert get_cosmic_record_store() is store
    catalogue = store.list_sources(CosmicDataLayer.ASTRONOMICAL_CATALOGUE)
    assert catalogue and {item.layer for item in catalogue} == {
        CosmicDataLayer.ASTRONOMICAL_CATALOGUE
    }
    assert store.get_source(catalogue[0].source_id) == catalogue[0]
    assert store.get_source("absent.source") is None
    records = store.list_records(layer=CosmicDataLayer.ASTRONOMICAL_CATALOGUE)
    subject = records[0].subject_id
    for_subject = store.list_records(subject_id=subject)
    assert {item.subject_id for item in for_subject} == {subject}
    refs = store.record_refs_for_subject(subject)
    assert refs[CosmicDataLayer.ASTRONOMICAL_CATALOGUE.value] in {
        item.record_id for item in for_subject
    }
    assert store.record_refs_for_subject("absent.subject") == {}
    assert frozenset(CosmicDataLayer) == _PHYSICAL_LAYERS | _INTERPRETIVE_LAYERS
    assert _PHYSICAL_LAYERS.isdisjoint(_INTERPRETIVE_LAYERS)
    unmapped_body = replace(ALL_BODIES["aldebaran"], key="unmapped_star", frequency_hz=None)
    unmapped_store = build_cosmic_record_store([unmapped_body])
    assert unmapped_store.get_record("catalogue:unmapped_star:j2000") is not None
    assert unmapped_store.get_record("culture:unmapped_star:v1") is not None
    assert unmapped_store.get_record("mapping:unmapped_star:frequency:v1") is None
    assert CosmicDataLayer.SPECULATIVE_MAPPING.value not in unmapped_store.record_refs_for_subject(
        "unmapped_star"
    )
