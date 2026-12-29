# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic Provenance
"""Versioned provenance records for astronomical and interpretive cosmic data.

The record model is deliberately stricter than the legacy catalogue. Physical
coordinates, cultural interpretations, and speculative audio mappings occupy
different records and different data fields. A consumer therefore cannot
accidentally treat an assigned frequency or zodiac label as an astronomical
measurement merely because both concern the same catalogue subject.

The bundled catalogue is an offline project snapshot. Its original upstream
citations and uncertainty estimates have not yet been reconstructed, so the
source declares that limitation rather than inventing authority or precision.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.cosmic.catalogue import CatalogueBody

COSMIC_RECORD_SCHEMA_ID = "fluctara.cosmic-record.v1"
COSMIC_SOURCE_SCHEMA_ID = "fluctara.cosmic-source.v1"
_SNAPSHOT_CREATED_AT = datetime(2026, 7, 30, tzinfo=UTC)

Identifier = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[a-z0-9][a-z0-9._:-]*$")]


class CosmicDataLayer(StrEnum):
    """Mutually exclusive evidence layer carried by a cosmic record."""

    MEASURED_ASTRONOMY = "measured_astronomy"
    SPACE_WEATHER_MEASUREMENT = "space_weather_measurement"
    ASTRONOMICAL_CATALOGUE = "astronomical_catalogue"
    COMPUTED_EPHEMERIS = "computed_ephemeris"
    USER_ANNOTATION = "user_annotation"
    SYNTHETIC = "synthetic"
    CULTURAL_INTERPRETATION = "cultural_interpretation"
    SPECULATIVE_HYPOTHESIS = "speculative_hypothesis"
    SPECULATIVE_MAPPING = "speculative_mapping"


class CosmicSourceKind(StrEnum):
    """Origin mechanism for one cosmic source."""

    OBSERVATORY = "observatory"
    SPACE_WEATHER_PROVIDER = "space_weather_provider"
    CATALOGUE = "catalogue"
    EPHEMERIS = "ephemeris"
    USER = "user"
    SIMULATOR = "simulator"
    CULTURAL_COMPILATION = "cultural_compilation"
    SPECULATIVE_DESIGN = "speculative_design"


class ProvenanceStatus(StrEnum):
    """Degree to which the source lineage has been independently resolved."""

    VERIFIED = "verified"
    DECLARED = "declared"
    UNVERIFIED = "unverified"


class ReferenceFrame(StrEnum):
    """Supported astronomical coordinate reference frames."""

    FK5_J2000 = "fk5_j2000"
    MEAN_ECLIPTIC_J2000 = "mean_ecliptic_j2000"
    ICRS = "icrs"
    GALACTIC_IAU1958 = "galactic_iau1958"
    TOPOCENTRIC_APPARENT = "topocentric_apparent"
    HELIOCENTRIC_MEAN_ECLIPTIC_J2000 = "heliocentric_mean_ecliptic_j2000"
    GEOCENTRIC_MEAN_ECLIPTIC_OF_DATE = "geocentric_mean_ecliptic_of_date"
    GEOCENTRIC_APPARENT_ECLIPTIC_OF_DATE = "geocentric_apparent_ecliptic_of_date"


class CoordinateKind(StrEnum):
    """Axis representation used by a coordinate value."""

    EQUATORIAL = "equatorial"
    LONGITUDE_LATITUDE = "longitude_latitude"
    ECLIPTIC_LONGITUDE = "ecliptic_longitude"


class TimeScale(StrEnum):
    """Time scale attached to an epoch or observation timestamp."""

    UTC = "utc"
    TT = "tt"
    TDB = "tdb"
    NOT_APPLICABLE = "not_applicable"


class UncertaintyStatus(StrEnum):
    """Whether a numeric coordinate uncertainty is known."""

    KNOWN = "known"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class CacheStatus(StrEnum):
    """Freshness state declared by a source adapter."""

    IMMUTABLE_SNAPSHOT = "immutable_snapshot"
    FRESH = "fresh"
    STALE = "stale"


class AvailabilityStatus(StrEnum):
    """Whether a record is live, cached, stale, unavailable, or simulated."""

    AVAILABLE = "available"
    CACHED_OFFLINE = "cached_offline"
    STALE = "stale"
    UNAVAILABLE = "unavailable"
    SIMULATED = "simulated"


_KIND_FOR_LAYER: dict[CosmicDataLayer, CosmicSourceKind] = {
    CosmicDataLayer.MEASURED_ASTRONOMY: CosmicSourceKind.OBSERVATORY,
    CosmicDataLayer.SPACE_WEATHER_MEASUREMENT: CosmicSourceKind.SPACE_WEATHER_PROVIDER,
    CosmicDataLayer.ASTRONOMICAL_CATALOGUE: CosmicSourceKind.CATALOGUE,
    CosmicDataLayer.COMPUTED_EPHEMERIS: CosmicSourceKind.EPHEMERIS,
    CosmicDataLayer.USER_ANNOTATION: CosmicSourceKind.USER,
    CosmicDataLayer.SYNTHETIC: CosmicSourceKind.SIMULATOR,
    CosmicDataLayer.CULTURAL_INTERPRETATION: CosmicSourceKind.CULTURAL_COMPILATION,
    CosmicDataLayer.SPECULATIVE_HYPOTHESIS: CosmicSourceKind.SPECULATIVE_DESIGN,
    CosmicDataLayer.SPECULATIVE_MAPPING: CosmicSourceKind.SPECULATIVE_DESIGN,
}

_PHYSICAL_LAYERS = frozenset(
    {
        CosmicDataLayer.MEASURED_ASTRONOMY,
        CosmicDataLayer.SPACE_WEATHER_MEASUREMENT,
        CosmicDataLayer.ASTRONOMICAL_CATALOGUE,
        CosmicDataLayer.COMPUTED_EPHEMERIS,
        CosmicDataLayer.SYNTHETIC,
    }
)
_INTERPRETIVE_LAYERS = frozenset(
    {
        CosmicDataLayer.USER_ANNOTATION,
        CosmicDataLayer.CULTURAL_INTERPRETATION,
        CosmicDataLayer.SPECULATIVE_HYPOTHESIS,
        CosmicDataLayer.SPECULATIVE_MAPPING,
    }
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must carry an explicit UTC offset")
    return value.astimezone(UTC)


class CosmicSource(BaseModel):
    """Versioned source identity, licence, attribution, and custody metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_id: Literal["fluctara.cosmic-source.v1"] = "fluctara.cosmic-source.v1"
    source_id: Identifier
    layer: CosmicDataLayer
    kind: CosmicSourceKind
    label: str = Field(min_length=1, max_length=240)
    version: str = Field(min_length=1, max_length=80)
    source_uri: str | None = Field(default=None, max_length=500)
    licence: str = Field(min_length=1, max_length=160)
    attribution: str = Field(min_length=1, max_length=1000)
    provenance_status: ProvenanceStatus
    retrieved_at: datetime | None = None
    offline_snapshot: bool
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("retrieved_at")
    @classmethod
    def _normalise_retrieved_at(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _as_utc(value)

    @model_validator(mode="after")
    def _match_kind_to_layer(self) -> CosmicSource:
        if _KIND_FOR_LAYER[self.layer] != self.kind:
            raise ValueError(f"source kind {self.kind} cannot represent layer {self.layer}")
        return self


class ObserverContext(BaseModel):
    """Geodetic observer location required by topocentric coordinates."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    latitude_degrees: float = Field(ge=-90.0, le=90.0)
    longitude_degrees: float = Field(ge=-180.0, le=180.0)
    elevation_metres: float = Field(default=0.0, ge=-500.0, le=100_000.0)


class CosmicCoordinate(BaseModel):
    """Frame- and epoch-qualified coordinate with explicit uncertainty status."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    frame: ReferenceFrame
    kind: CoordinateKind
    epoch: str = Field(min_length=1, max_length=80)
    right_ascension_hours: float | None = Field(default=None, ge=0.0, lt=24.0)
    declination_degrees: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude_degrees: float | None = Field(default=None, ge=0.0, lt=360.0)
    latitude_degrees: float | None = Field(default=None, ge=-90.0, le=90.0)
    observer: ObserverContext | None = None
    uncertainty_status: UncertaintyStatus
    uncertainty_arcsec: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def _validate_axes_and_context(self) -> CosmicCoordinate:
        equatorial = self.kind == CoordinateKind.EQUATORIAL
        if equatorial:
            if self.right_ascension_hours is None or self.declination_degrees is None:
                raise ValueError("equatorial coordinates require right ascension and declination")
            if self.longitude_degrees is not None or self.latitude_degrees is not None:
                raise ValueError("equatorial coordinates cannot carry longitude/latitude axes")
        elif self.kind == CoordinateKind.LONGITUDE_LATITUDE:
            if self.longitude_degrees is None or self.latitude_degrees is None:
                raise ValueError("longitude/latitude coordinates require both angular axes")
            if self.right_ascension_hours is not None or self.declination_degrees is not None:
                raise ValueError("longitude/latitude coordinates cannot carry equatorial axes")
        else:
            if self.frame != ReferenceFrame.GEOCENTRIC_APPARENT_ECLIPTIC_OF_DATE:
                raise ValueError("longitude-only coordinates require an apparent geocentric frame")
            if self.longitude_degrees is None or any(
                axis is not None
                for axis in (
                    self.latitude_degrees,
                    self.right_ascension_hours,
                    self.declination_degrees,
                )
            ):
                raise ValueError("longitude-only coordinates cannot invent other angular axes")
        if self.frame == ReferenceFrame.TOPOCENTRIC_APPARENT and self.observer is None:
            raise ValueError("topocentric coordinates require an observer")
        if self.frame != ReferenceFrame.TOPOCENTRIC_APPARENT and self.observer is not None:
            raise ValueError("observer context is only valid for topocentric coordinates")
        known = self.uncertainty_status == UncertaintyStatus.KNOWN
        if known != (self.uncertainty_arcsec is not None):
            raise ValueError("numeric uncertainty is required exactly when status is known")
        return self


class CosmicTimeContext(BaseModel):
    """Epoch and optional observation time with an explicit time scale."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    epoch: str = Field(min_length=1, max_length=80)
    time_scale: TimeScale
    observed_at: datetime | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None

    @field_validator("observed_at", "valid_from", "valid_until")
    @classmethod
    def _normalise_observed_at(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _as_utc(value)

    @model_validator(mode="after")
    def _validate_time_range(self) -> CosmicTimeContext:
        if (
            self.valid_from is not None
            and self.valid_until is not None
            and self.valid_until < self.valid_from
        ):
            raise ValueError("valid_until cannot precede valid_from")
        return self


class TransformationStep(BaseModel):
    """One reproducible coordinate transformation in a record lineage."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    algorithm: str = Field(min_length=1, max_length=240)
    version: str = Field(min_length=1, max_length=80)
    input_frame: ReferenceFrame
    output_frame: ReferenceFrame
    parameters: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _require_frame_change(self) -> TransformationStep:
        if self.input_frame == self.output_frame:
            raise ValueError("a transformation must change reference frame")
        return self


class FreshnessContext(BaseModel):
    """Cache, staleness, generation time, and offline-availability contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    generated_at: datetime
    valid_until: datetime | None = None
    cache_status: CacheStatus
    availability: AvailabilityStatus
    offline_available: bool
    availability_reason: str | None = Field(default=None, max_length=1000)
    fallback_used: bool = False
    fallback_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("generated_at", "valid_until")
    @classmethod
    def _normalise_timestamp(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _as_utc(value)

    @model_validator(mode="after")
    def _validate_validity_window(self) -> FreshnessContext:
        if self.valid_until is not None and self.valid_until < self.generated_at:
            raise ValueError("valid_until cannot precede generated_at")
        if self.cache_status == CacheStatus.FRESH and self.valid_until is None:
            raise ValueError("fresh cache entries require valid_until")
        if self.cache_status == CacheStatus.STALE and self.availability != AvailabilityStatus.STALE:
            raise ValueError("stale cache status requires stale availability")
        if self.availability == AvailabilityStatus.CACHED_OFFLINE and not self.offline_available:
            raise ValueError("cached-offline records must be available offline")
        if self.availability == AvailabilityStatus.UNAVAILABLE and not self.availability_reason:
            raise ValueError("unavailable records require an explanatory reason")
        if self.fallback_used != (self.fallback_reason is not None):
            raise ValueError("fallback_reason is required exactly when fallback_used is true")
        return self

    def is_stale_at(self, moment: datetime) -> bool:
        """Return whether the record must be treated as stale at ``moment``."""
        checked = _as_utc(moment)
        return self.availability in {AvailabilityStatus.STALE, AvailabilityStatus.UNAVAILABLE} or (
            self.valid_until is not None and checked > self.valid_until
        )


class CosmicRecord(BaseModel):
    """One typed cosmic datum with a source, coordinates, and claim firewall."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_id: Literal["fluctara.cosmic-record.v1"] = "fluctara.cosmic-record.v1"
    record_id: Identifier
    subject_id: Identifier
    layer: CosmicDataLayer
    source_id: Identifier
    time: CosmicTimeContext
    coordinates: tuple[CosmicCoordinate, ...] = ()
    transformations: tuple[TransformationStep, ...] = ()
    astronomical_data: dict[str, JsonValue] | None = None
    interpretive_data: dict[str, JsonValue] | None = None
    freshness: FreshnessContext
    provenance_note: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _enforce_layer_firewall(self) -> CosmicRecord:
        if self.layer in _PHYSICAL_LAYERS:
            if self.astronomical_data is None or self.interpretive_data is not None:
                raise ValueError("physical layers require only astronomical_data")
        else:
            if self.interpretive_data is None or self.astronomical_data is not None:
                raise ValueError("interpretive layers require only interpretive_data")
            if self.coordinates or self.transformations:
                raise ValueError("interpretive records cannot carry astronomical coordinates")
        if (
            self.layer
            in {
                CosmicDataLayer.MEASURED_ASTRONOMY,
                CosmicDataLayer.SPACE_WEATHER_MEASUREMENT,
                CosmicDataLayer.COMPUTED_EPHEMERIS,
            }
            and self.freshness.availability != AvailabilityStatus.UNAVAILABLE
            and self.time.observed_at is None
        ):
            raise ValueError(
                "live measurement and ephemeris records require an observation instant"
            )
        simulated = self.freshness.availability == AvailabilityStatus.SIMULATED
        if simulated != (self.layer == CosmicDataLayer.SYNTHETIC):
            raise ValueError("simulated availability is reserved for synthetic records")
        if self.freshness.availability == AvailabilityStatus.UNAVAILABLE and (
            self.coordinates or self.transformations
        ):
            raise ValueError("unavailable records cannot carry coordinates")
        return self


class CosmicRecordStore:
    """Copy-isolated, versioned registry enforcing source/record layer agreement."""

    def __init__(self, sources: Iterable[CosmicSource], records: Iterable[CosmicRecord]) -> None:
        """Initialise an immutable store after validating source and record agreement.

        Parameters
        ----------
        sources : Iterable[CosmicSource]
            Unique provenance source definitions.
        records : Iterable[CosmicRecord]
            Cosmic records whose ``source_id`` and ``layer`` must match a registered source.

        Raises
        ------
        ValueError
            If a duplicate source or record ID is supplied, or a record references an
            unknown source or mismatched evidence layer.
        """
        self._sources: dict[str, CosmicSource] = {}
        self._records: dict[str, CosmicRecord] = {}
        for source in sources:
            if source.source_id in self._sources:
                raise ValueError(f"duplicate cosmic source: {source.source_id}")
            self._sources[source.source_id] = source.model_copy(deep=True)
        for record in records:
            if record.record_id in self._records:
                raise ValueError(f"duplicate cosmic record: {record.record_id}")
            resolved_source = self._sources.get(record.source_id)
            if resolved_source is None:
                raise ValueError(
                    f"unknown source for record {record.record_id}: {record.source_id}"
                )
            if resolved_source.layer != record.layer:
                raise ValueError(f"source/record layer mismatch for {record.record_id}")
            self._records[record.record_id] = record.model_copy(deep=True)

    def list_sources(self, layer: CosmicDataLayer | None = None) -> list[CosmicSource]:
        """Return source copies, optionally limited to one evidence layer."""
        return [
            source.model_copy(deep=True)
            for source in self._sources.values()
            if layer is None or source.layer == layer
        ]

    def get_source(self, source_id: str) -> CosmicSource | None:
        """Return a source copy by identifier, or ``None`` when absent."""
        source = self._sources.get(source_id)
        return None if source is None else source.model_copy(deep=True)

    def list_records(
        self,
        *,
        layer: CosmicDataLayer | None = None,
        subject_id: str | None = None,
    ) -> list[CosmicRecord]:
        """Return record copies filtered by evidence layer and/or subject."""
        return [
            record.model_copy(deep=True)
            for record in self._records.values()
            if (layer is None or record.layer == layer)
            and (subject_id is None or record.subject_id == subject_id)
        ]

    def get_record(self, record_id: str) -> CosmicRecord | None:
        """Return a record copy by identifier, or ``None`` when absent."""
        record = self._records.get(record_id)
        return None if record is None else record.model_copy(deep=True)

    def record_refs_for_subject(self, subject_id: str) -> dict[str, str]:
        """Map each available evidence layer to its record identifier."""
        return {
            record.layer.value: record.record_id
            for record in self._records.values()
            if record.subject_id == subject_id
        }


_CATALOGUE_SOURCE = CosmicSource(
    source_id="fluctara.extended-catalogue.v1",
    layer=CosmicDataLayer.ASTRONOMICAL_CATALOGUE,
    kind=CosmicSourceKind.CATALOGUE,
    label="Fluctara extended offline cosmic catalogue",
    version="1",
    source_uri="urn:fluctara:cosmic:extended-catalogue:v1",
    licence="unknown",
    attribution="Legacy Fluctara/CCW manually compiled catalogue",
    provenance_status=ProvenanceStatus.UNVERIFIED,
    retrieved_at=None,
    offline_snapshot=True,
    notes="Upstream citations, per-field dates, and uncertainty estimates require reconstruction.",
)

_CULTURAL_SOURCE = CosmicSource(
    source_id="fluctara.cultural-cosmic.v1",
    layer=CosmicDataLayer.CULTURAL_INTERPRETATION,
    kind=CosmicSourceKind.CULTURAL_COMPILATION,
    label="Fluctara cultural cosmic annotations",
    version="1",
    source_uri="urn:fluctara:cosmic:cultural:v1",
    licence="AGPL-3.0-or-later",
    attribution="Fluctara cultural and astrological compilation",
    provenance_status=ProvenanceStatus.DECLARED,
    retrieved_at=None,
    offline_snapshot=True,
    notes="Cultural tradition and entertainment data; not astronomical or clinical evidence.",
)

_MAPPING_SOURCE = CosmicSource(
    source_id="fluctara.speculative-frequency-map.v1",
    layer=CosmicDataLayer.SPECULATIVE_MAPPING,
    kind=CosmicSourceKind.SPECULATIVE_DESIGN,
    label="Fluctara speculative body-to-frequency mapping",
    version="1",
    source_uri="urn:fluctara:cosmic:frequency-map:v1",
    licence="AGPL-3.0-or-later",
    attribution="Fluctara experimental audio-design mapping",
    provenance_status=ProvenanceStatus.DECLARED,
    retrieved_at=None,
    offline_snapshot=True,
    notes="Assigned design values; not measured emission frequencies or evidence of entrainment.",
)

_EPHEMERIS_SPK_SOURCE = CosmicSource(
    source_id="fluctara.ephemeris.jpl-spk.v1",
    layer=CosmicDataLayer.COMPUTED_EPHEMERIS,
    kind=CosmicSourceKind.EPHEMERIS,
    label="JPL development ephemeris (SPK) observed through Skyfield",
    version="1",
    source_uri="https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de421.bsp",
    licence="Not stated by the provider",
    attribution="NASA/JPL Solar System Dynamics; Skyfield (MIT licence)",
    provenance_status=ProvenanceStatus.VERIFIED,
    retrieved_at=None,
    offline_snapshot=False,
    notes=(
        "Serves positions only where the operator has installed the file. Apparent geocentric "
        "longitudes of date agree with JPL Horizons within 1.8 arcseconds over 1900-2052. "
        "Positions are computed per request; the responses carry the ephemeris record."
    ),
)

_EPHEMERIS_APPROXIMATE_SOURCE = CosmicSource(
    source_id="fluctara.ephemeris.approximate.v1",
    layer=CosmicDataLayer.COMPUTED_EPHEMERIS,
    kind=CosmicSourceKind.EPHEMERIS,
    label="Fluctara approximate ephemeris",
    version="1",
    source_uri="https://ssd.jpl.nasa.gov/planets/approx_pos.html",
    licence="AGPL-3.0-or-later (implementation); published element tables",
    attribution=(
        "JPL approximate Keplerian elements (Standish); Meeus, Astronomical Algorithms, ch. 47; "
        "JPL Horizons osculating elements for Pluto and Chiron"
    ),
    provenance_status=ProvenanceStatus.VERIFIED,
    retrieved_at=None,
    offline_snapshot=True,
    notes=(
        "Serves positions when no JPL file is installed or a moment lies outside it. Worst "
        "residual against JPL Horizons over 1800-2200 is 0.37 degrees (Saturn). Positions are "
        "computed per request; the responses carry the ephemeris record."
    ),
)

_SPACE_WEATHER_UNAVAILABLE_SOURCE = CosmicSource(
    source_id="fluctara.space-weather.unconfigured.v1",
    layer=CosmicDataLayer.SPACE_WEATHER_MEASUREMENT,
    kind=CosmicSourceKind.SPACE_WEATHER_PROVIDER,
    label="Unconfigured measured space-weather provider",
    version="1",
    source_uri=None,
    licence="unknown",
    attribution="No provider configured",
    provenance_status=ProvenanceStatus.UNVERIFIED,
    retrieved_at=None,
    offline_snapshot=False,
    notes="No live values are emitted until a licensed, attributable provider is configured.",
)

_CULTURAL_PROPERTY_KEYS = frozenset(
    {"nature", "royal_star", "watcher", "zodiac_tradition", "name_meaning"}
)


def _snapshot_freshness() -> FreshnessContext:
    return FreshnessContext(
        generated_at=_SNAPSHOT_CREATED_AT,
        cache_status=CacheStatus.IMMUTABLE_SNAPSHOT,
        availability=AvailabilityStatus.CACHED_OFFLINE,
        offline_available=True,
    )


def _unavailable_freshness(reason: str) -> FreshnessContext:
    return FreshnessContext(
        generated_at=_SNAPSHOT_CREATED_AT,
        cache_status=CacheStatus.IMMUTABLE_SNAPSHOT,
        availability=AvailabilityStatus.UNAVAILABLE,
        offline_available=False,
        availability_reason=reason,
    )


class CatalogueSourceAdapter:
    """Adapt a legacy catalogue body into a strictly astronomical record."""

    source = _CATALOGUE_SOURCE

    def adapt(self, body: CatalogueBody) -> CosmicRecord:
        """Return the physical catalogue record for ``body`` without interpretations."""
        ecliptic = body.ecliptic
        physical_properties = {
            key: value
            for key, value in body.properties.items()
            if key not in _CULTURAL_PROPERTY_KEYS
        }
        return CosmicRecord(
            record_id=f"catalogue:{body.key}:j2000",
            subject_id=body.key,
            layer=CosmicDataLayer.ASTRONOMICAL_CATALOGUE,
            source_id=self.source.source_id,
            time=CosmicTimeContext(epoch="J2000.0", time_scale=TimeScale.TT),
            coordinates=(
                CosmicCoordinate(
                    frame=ReferenceFrame.FK5_J2000,
                    kind=CoordinateKind.EQUATORIAL,
                    epoch="J2000.0",
                    right_ascension_hours=body.equatorial.ra_hours,
                    declination_degrees=body.equatorial.dec_degrees,
                    uncertainty_status=UncertaintyStatus.UNKNOWN,
                ),
                CosmicCoordinate(
                    frame=ReferenceFrame.MEAN_ECLIPTIC_J2000,
                    kind=CoordinateKind.LONGITUDE_LATITUDE,
                    epoch="J2000.0",
                    longitude_degrees=ecliptic.longitude,
                    latitude_degrees=ecliptic.latitude,
                    uncertainty_status=UncertaintyStatus.UNKNOWN,
                ),
            ),
            transformations=(
                TransformationStep(
                    algorithm="Meeus chapter 13 equatorial-to-ecliptic transform",
                    version="fluctara.geometry.v1",
                    input_frame=ReferenceFrame.FK5_J2000,
                    output_frame=ReferenceFrame.MEAN_ECLIPTIC_J2000,
                    parameters={"mean_obliquity_degrees": 23.439291},
                ),
            ),
            astronomical_data={
                "name": body.name,
                "body_type": body.body_type.value,
                "scale": body.scale.value,
                "distance_light_years": body.distance_ly,
                "apparent_magnitude": body.magnitude,
                "catalogue_properties": physical_properties,
            },
            freshness=_snapshot_freshness(),
            provenance_note=(
                "Offline J2000 snapshot. Coordinates are usable for exploration, but original "
                "upstream citations and uncertainties remain explicitly unresolved."
            ),
        )


class InterpretationSourceAdapter:
    """Adapt cultural annotations and frequency assignments into separate records."""

    cultural_source = _CULTURAL_SOURCE
    mapping_source = _MAPPING_SOURCE

    def adapt(self, body: CatalogueBody) -> list[CosmicRecord]:
        """Return zero or more non-astronomical interpretation records for ``body``."""
        records: list[CosmicRecord] = []
        cultural = {
            key: value for key, value in body.properties.items() if key in _CULTURAL_PROPERTY_KEYS
        }
        if cultural:
            records.append(
                CosmicRecord(
                    record_id=f"culture:{body.key}:v1",
                    subject_id=body.key,
                    layer=CosmicDataLayer.CULTURAL_INTERPRETATION,
                    source_id=self.cultural_source.source_id,
                    time=CosmicTimeContext(
                        epoch="not_applicable", time_scale=TimeScale.NOT_APPLICABLE
                    ),
                    interpretive_data={
                        "name": body.name,
                        "annotations": cultural,
                        "zodiac_sign_from_j2000_projection": body.zodiac_sign,
                        "degree_in_sign_from_j2000_projection": body.ecliptic.degree_in_sign,
                    },
                    freshness=_snapshot_freshness(),
                    provenance_note=(
                        "Cultural/astrological annotation kept separate from astronomical claims."
                    ),
                )
            )
        if body.frequency_hz is not None:
            records.append(
                CosmicRecord(
                    record_id=f"mapping:{body.key}:frequency:v1",
                    subject_id=body.key,
                    layer=CosmicDataLayer.SPECULATIVE_MAPPING,
                    source_id=self.mapping_source.source_id,
                    time=CosmicTimeContext(
                        epoch="not_applicable", time_scale=TimeScale.NOT_APPLICABLE
                    ),
                    interpretive_data={
                        "name": body.name,
                        "mapping_kind": "audio_design_frequency",
                        "frequency_hz": body.frequency_hz,
                        "measured_celestial_emission": False,
                        "validated_entrainment_effect": False,
                    },
                    freshness=_snapshot_freshness(),
                    provenance_note=(
                        "Experimental audio-design assignment; it is neither a measured celestial "
                        "frequency nor evidence of a biological effect."
                    ),
                )
            )
        return records


class UnavailableSourceAdapter:
    """Emit honest unavailable states instead of fabricated live provider values.

    The computed-ephemeris layer used to appear here as blocked. Its two sources are now
    registered, and its positions are computed per request by the sky, natal and lunation
    routes, which return the ephemeris record themselves; the static store holds no ephemeris
    records because a record needs an observation instant.
    """

    sources = (_SPACE_WEATHER_UNAVAILABLE_SOURCE,)

    def adapt(self) -> list[CosmicRecord]:
        """Return the explicit unconfigured space-weather record."""
        weather_reason = (
            "No licensed and attributable measured space-weather provider is configured."
        )
        return [
            CosmicRecord(
                record_id="availability:space-weather:unconfigured:v1",
                subject_id="space-weather-provider",
                layer=CosmicDataLayer.SPACE_WEATHER_MEASUREMENT,
                source_id=_SPACE_WEATHER_UNAVAILABLE_SOURCE.source_id,
                time=CosmicTimeContext(epoch="unavailable", time_scale=TimeScale.NOT_APPLICABLE),
                astronomical_data={"status": "unavailable"},
                freshness=_unavailable_freshness(weather_reason),
                provenance_note=weather_reason,
            ),
        ]


def build_cosmic_record_store(bodies: Iterable[CatalogueBody]) -> CosmicRecordStore:
    """Build the immutable offline store from legacy catalogue bodies."""
    catalogue_adapter = CatalogueSourceAdapter()
    interpretation_adapter = InterpretationSourceAdapter()
    unavailable_adapter = UnavailableSourceAdapter()
    records: list[CosmicRecord] = []
    for body in bodies:
        records.append(catalogue_adapter.adapt(body))
        records.extend(interpretation_adapter.adapt(body))
    records.extend(unavailable_adapter.adapt())
    return CosmicRecordStore(
        sources=(
            _CATALOGUE_SOURCE,
            _CULTURAL_SOURCE,
            _MAPPING_SOURCE,
            _EPHEMERIS_SPK_SOURCE,
            _EPHEMERIS_APPROXIMATE_SOURCE,
            *unavailable_adapter.sources,
        ),
        records=records,
    )


_store: CosmicRecordStore | None = None


@made_once
def get_cosmic_record_store() -> CosmicRecordStore:
    """Return the process-wide provenance store built from the extended catalogue."""
    global _store
    if _store is None:
        from fluctara.cosmic.catalogue import ALL_BODIES

        _store = build_cosmic_record_store(ALL_BODIES.values())
    return _store


def cosmic_schema_bundle() -> dict[str, Any]:
    """Return discoverable JSON Schemas for source and record version 1."""
    return {
        "schema_version": 1,
        "record_schema_id": COSMIC_RECORD_SCHEMA_ID,
        "source_schema_id": COSMIC_SOURCE_SCHEMA_ID,
        "record": CosmicRecord.model_json_schema(),
        "source": CosmicSource.model_json_schema(),
    }
