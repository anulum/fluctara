# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Computed Ephemeris Records
"""Adapt chart longitudes into typed, source-bound cosmic records.

The chart ephemeris supplies longitude and speed, not latitude or a calibrated
per-body uncertainty. Records therefore expose only longitude and mark numeric
uncertainty unknown. Chart place affects houses, not these geocentric positions.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from hashlib import sha256

from fluctara.cosmic.astrology import Planet, PlanetPosition
from fluctara.cosmic.ephemeris import SPK_BODIES, EphemerisSource
from fluctara.cosmic.provenance import (
    AvailabilityStatus,
    CacheStatus,
    CoordinateKind,
    CosmicCoordinate,
    CosmicDataLayer,
    CosmicRecord,
    CosmicTimeContext,
    FreshnessContext,
    ReferenceFrame,
    TimeScale,
    TransformationStep,
    UncertaintyStatus,
)

_OUTPUT_FRAME = ReferenceFrame.GEOCENTRIC_APPARENT_ECLIPTIC_OF_DATE
_SPK_SOURCE_ID = "fluctara.ephemeris.jpl-spk.v1"
_APPROXIMATE_SOURCE_ID = "fluctara.ephemeris.approximate.v1"


def _transformation(body: str, from_spk: bool, kernel: str) -> TransformationStep:
    """Name the existing solver path without claiming an uncomputed coordinate."""
    if from_spk:
        return TransformationStep(
            algorithm="Skyfield Earth.observe(target).apparent().ecliptic_latlon(epoch='date')",
            version="skyfield-spk-v1",
            input_frame=ReferenceFrame.ICRS,
            output_frame=_OUTPUT_FRAME,
            parameters={
                "observer": "earth_geocentre",
                "kernel": kernel,
                "time_conversion": "UTC Julian day passed to Skyfield as UT1",
            },
        )
    if body in {"moon", "north_node"}:
        return TransformationStep(
            algorithm=(
                "Meeus lunar longitude plus nutation"
                if body == "moon"
                else "Meeus mean ascending node plus nutation"
            ),
            version="fluctara-approximate-v1",
            input_frame=ReferenceFrame.GEOCENTRIC_MEAN_ECLIPTIC_OF_DATE,
            output_frame=_OUTPUT_FRAME,
            parameters={
                "observer": "earth_geocentre",
                "time_conversion": "UTC to TT via Espenak-Meeus delta T",
            },
        )
    return TransformationStep(
        algorithm="JPL elements to geocentric apparent longitude of date",
        version="fluctara-approximate-v1",
        input_frame=ReferenceFrame.HELIOCENTRIC_MEAN_ECLIPTIC_J2000,
        output_frame=_OUTPUT_FRAME,
        parameters={
            "observer": "earth_geocentre",
            "time_conversion": "UTC to TT via Espenak-Meeus delta T",
            "operations": [
                "earth subtraction",
                "light-time iteration",
                "annual aberration",
                "IAU 1976 precession",
                "IAU 1980 nutation terms",
            ],
        },
    )


def position_records(
    moment: datetime,
    positions: Mapping[Planet, PlanetPosition],
    source: EphemerisSource,
    kernel: str,
    extrapolated: tuple[str, ...],
) -> dict[Planet, CosmicRecord]:
    """Return one computed record per chart body at ``moment``.

    Parameters
    ----------
    moment : datetime
        Requested offset-qualified UTC instant; it is not a retrieval timestamp.
    positions : Mapping[Planet, PlanetPosition]
        Actual chart positions from the ephemeris for this instant.
    source : EphemerisSource
        Receipt of that calculation. SPK series still use the approximate
        model for bodies absent from the SPK file.
    kernel : str
        Receipt of that calculation. SPK series still use the approximate
        model for bodies absent from the SPK file.
    extrapolated : tuple[str, ...]
        Receipt of that calculation. SPK series still use the approximate
        model for bodies absent from the SPK file.

    Returns
    -------
    dict[Planet, CosmicRecord]
        Source-bound, longitude-only records with no invented latitude or
        numeric uncertainty.

    Raises
    ------
    ValueError
        If ``moment`` has no UTC offset.
    """
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("computed position records require an offset-qualified moment")
    observed_at = moment.astimezone(UTC)
    generated_at = datetime.now(UTC)
    records: dict[Planet, CosmicRecord] = {}
    for planet, position in positions.items():
        body = planet.value
        from_spk = source == EphemerisSource.JPL_SPK and body in SPK_BODIES
        source_id = _SPK_SOURCE_ID if from_spk else _APPROXIMATE_SOURCE_ID
        identity = f"{source_id}|{kernel if from_spk else ''}|{body}|{observed_at.isoformat()}"
        digest = sha256(identity.encode("utf-8")).hexdigest()[:24]
        records[planet] = CosmicRecord(
            record_id=f"ephemeris:{body}:{digest}",
            subject_id=body,
            layer=CosmicDataLayer.COMPUTED_EPHEMERIS,
            source_id=source_id,
            time=CosmicTimeContext(
                epoch=observed_at.isoformat(),
                time_scale=TimeScale.UTC,
                observed_at=observed_at,
            ),
            coordinates=(
                CosmicCoordinate(
                    frame=_OUTPUT_FRAME,
                    kind=CoordinateKind.ECLIPTIC_LONGITUDE,
                    epoch=observed_at.isoformat(),
                    longitude_degrees=position.longitude,
                    uncertainty_status=UncertaintyStatus.UNKNOWN,
                ),
            ),
            transformations=(_transformation(body, from_spk, kernel),),
            astronomical_data={
                "observer": "earth_geocentre",
                "longitude_speed_degrees_per_day": position.speed,
                "extrapolated": body in extrapolated,
                "kernel": kernel if from_spk else None,
            },
            freshness=FreshnessContext(
                generated_at=generated_at,
                cache_status=CacheStatus.IMMUTABLE_SNAPSHOT,
                availability=AvailabilityStatus.AVAILABLE,
                offline_available=False,
            ),
            provenance_note=(
                "Computed apparent geocentric ecliptic longitude of date. The solver does not "
                "supply latitude or a calibrated per-body numerical uncertainty. A supplied "
                "chart place affects houses, not this body's geocentric position."
            ),
        )
    return records
