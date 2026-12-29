# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic
"""REST endpoints for cosmic geometry and astrology."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from fluctara.refusals import refusal_detail

if TYPE_CHECKING:
    from datetime import datetime

from fluctara.api.v1.deps import get_current_user_id
from fluctara.cosmic.astrology import AstrologyCalculator, effective_house_system
from fluctara.cosmic.catalogue import (
    CatalogueBody,
    CosmicBodyType,
    CosmicCatalogue,
    get_catalogue,
)
from fluctara.cosmic.geometry import CosmicGeometry, CosmicScale
from fluctara.cosmic.provenance import (
    CosmicDataLayer,
    CosmicRecordStore,
    cosmic_schema_bundle,
    get_cosmic_record_store,
)
from fluctara.cosmic.sonification import (
    SonificationCompileRequest,
    SonificationRenderError,
    compile_sonification,
    sonification_schema_bundle,
)
from fluctara.cosmic.tradition import TRADITION_DISCLAIMER
from fluctara.first_use import made_once

_DISCLAIMER = TRADITION_DISCLAIMER
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/cosmic", tags=["cosmic (experimental)"])
UserId = Annotated[str, Depends(get_current_user_id)]

_geo: CosmicGeometry | None = None
_astro: AstrologyCalculator | None = None


@made_once
def _lazy_geo() -> CosmicGeometry:
    global _geo
    if _geo is None:
        _geo = CosmicGeometry()
    return _geo


def _lazy_catalogue() -> CosmicCatalogue:
    return get_catalogue()


def _lazy_provenance_store() -> CosmicRecordStore:
    return get_cosmic_record_store()


@made_once
def _lazy_astro() -> AstrologyCalculator:
    global _astro
    if _astro is None:
        _astro = AstrologyCalculator()
    return _astro


def _catalogue_body_payload(body: CatalogueBody) -> dict[str, Any]:
    payload = body.to_dict()
    payload["provenance_record_refs"] = _lazy_provenance_store().record_refs_for_subject(body.key)
    payload["legacy_mixed_fields"] = {
        "frequency_hz": "deprecated compatibility field; use the speculative_mapping record",
        "properties": "deprecated mixed field; use typed provenance records",
    }
    return payload


def _birth_moment(year: int, month: int, day: int, hour: float) -> datetime:
    """Build a birth/transit ``datetime``, answering 400 on an impossible moment.

    The request bounds hold ``month`` in 1–12 and ``day`` in 1–31, but they
    cannot reject a day that does not exist in that month (31 February) nor an
    out-of-range or non-finite ``hour``. ``datetime`` raises ``ValueError`` for
    a bad calendar date and either ``ValueError`` or ``OverflowError`` when the
    coerced hour is out of range or non-finite — all of which must surface as a
    400, never an unhandled 500.

    The refusal names the impossible part in a fixed sentence rather than
    returning Python's own message ("day is out of range for month",
    "cannot convert float infinity to integer"). The accepted moments are
    exactly the ones ``datetime`` accepts: an hour whose integer part is 0–23.
    """
    import calendar
    import math
    from datetime import MAXYEAR, MINYEAR, datetime

    if not MINYEAR <= year <= MAXYEAR:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid date/time: the year must be from {MINYEAR} to {MAXYEAR}",
        )
    if day > calendar.monthrange(year, month)[1]:
        raise HTTPException(
            status_code=400, detail=f"Invalid date/time: {year:04d}-{month:02d} has no day {day}"
        )
    if not math.isfinite(hour) or not 0 <= int(hour) <= 23:
        raise HTTPException(
            status_code=400,
            detail="Invalid date/time: the hour must be a finite number from 0 to below 24",
        )
    return datetime(year, month, day, int(hour), int((hour % 1) * 60))


class ChartRequest(BaseModel):
    """Birth date, decimal UT hour and place for a chart."""

    model_config = ConfigDict(allow_inf_nan=False)
    year: int
    month: int = Field(ge=1, le=12)
    day: int = Field(ge=1, le=31)
    hour: float = 12.0
    latitude: float = Field(0.0, ge=-90.0, le=90.0)
    longitude: float = Field(0.0, ge=-180.0, le=180.0)
    house_system: str = Field("whole_sign", pattern="^(whole_sign|equal|placidus)$")


class TransitRequest(BaseModel):
    """Birth data plus the moment whose transiting positions aspect the chart."""

    model_config = ConfigDict(allow_inf_nan=False)
    # Natal (birth) moment and place.
    year: int
    month: int = Field(ge=1, le=12)
    day: int = Field(ge=1, le=31)
    hour: float = 12.0
    latitude: float = Field(0.0, ge=-90.0, le=90.0)
    longitude: float = Field(0.0, ge=-180.0, le=180.0)
    # The moment to evaluate transiting planets at.
    transit_year: int
    transit_month: int = Field(ge=1, le=12)
    transit_day: int = Field(ge=1, le=31)
    transit_hour: float = 12.0
    orb_factor: float = Field(1.0, gt=0.0, le=3.0)


@router.get("/bodies")
def get_bodies() -> Any:
    """Lean cosmic-body catalogue with each body's name, scale and frequency."""
    bodies = _lazy_geo().get_all_bodies()
    return {
        "bodies": {
            k: {"name": v.name, "scale": v.scale, "freq_hz": v.frequency_hz}
            for k, v in bodies.items()
        }
    }


@router.get("/bodies/{name}")
def get_body(name: str) -> Any:
    """Return a single lean-catalogue body by key; an ``error`` field if the key is unknown."""
    body = _lazy_geo().get_body(name)
    if body is None:
        return {"error": f"Unknown body: {name}"}
    return {"name": body.name, "scale": body.scale, "freq_hz": body.frequency_hz}


@router.get("/alignments")
def get_alignments(
    ecliptic_lon: float = Query(0.0, allow_inf_nan=False),
    orb: float = Query(5.0, ge=0.0, le=180.0, allow_inf_nan=False),
) -> Any:
    """Catalogue bodies conjunct the given ecliptic longitude within ``orb`` degrees."""
    return {"alignments": _lazy_geo().get_alignments(ecliptic_lon, orb)}


@router.get("/frequencies")
def get_frequency_mappings() -> Any:
    """Legacy experimental ``body → frequency_hz`` audio-design assignments."""
    return {
        "mappings": _lazy_geo().get_frequency_mappings(),
        "data_layer": CosmicDataLayer.SPECULATIVE_MAPPING,
        "disclaimer": (
            "Assigned design values; not measured celestial emissions or evidence of effect."
        ),
    }


@router.get("/pulsars/brainwave")
def pulsar_brainwave() -> Any:
    """Pulsar subharmonic frequencies that fall inside the 0.5–100 Hz brainwave band."""
    return {"frequencies": _lazy_geo().get_pulsar_brainwave_frequencies()}


@router.post("/chart")
def calculate_chart(req: ChartRequest) -> Any:
    """Full natal chart for a birth moment and place in the chosen house system.

    Accepts ``whole_sign``, ``equal`` or ``placidus``. ``house_system`` in the response is the
    system used — ``porphyry`` for a Placidus request within the polar circles, where Placidus
    does not exist — and ``requested_house_system`` the one asked for. Coordinates outside
    ±90° latitude or ±180° longitude are refused. The response carries the experimental-use
    disclaimer.
    """
    dt = _birth_moment(req.year, req.month, req.day, req.hour)
    chart = _lazy_astro().calculate_chart(
        dt, req.latitude, req.longitude, house_system=req.house_system
    )
    result = _lazy_astro().chart_to_dict(chart)
    result["house_system"] = effective_house_system(req.house_system, req.latitude)
    result["requested_house_system"] = req.house_system
    result["disclaimer"] = _DISCLAIMER
    return result


@router.get("/chart")
def calculate_chart_for_frontend() -> Any:
    """Frontend read alias using the current UTC timestamp and origin coordinates."""
    from datetime import UTC, datetime

    chart = _lazy_astro().calculate_chart(datetime.now(UTC), 0.0, 0.0)
    result = _lazy_astro().chart_to_dict(chart)
    result["disclaimer"] = _DISCLAIMER
    return result


@router.post("/arabic-parts")
def arabic_parts(req: ChartRequest) -> Any:
    """Arabic Parts (Lots) for a birth chart, with day/night sect applied."""
    from fluctara.cosmic.arabic_parts import compute_all_parts

    dt = _birth_moment(req.year, req.month, req.day, req.hour)
    chart = _lazy_astro().calculate_chart(dt, req.latitude, req.longitude)
    parts = compute_all_parts(chart.ascendant, chart.positions, chart.houses)
    return {
        "ascendant": round(chart.ascendant, 2),
        "parts": [
            {
                "key": p.key,
                "name": p.name,
                "formula": p.formula,
                "longitude": round(p.longitude, 2),
                "sign": p.sign.value,
                "degree": round(p.degree_in_sign, 2),
                "meaning": p.meaning,
            }
            for p in parts
        ],
        "disclaimer": _DISCLAIMER,
    }


@router.post("/transits")
def transits(req: TransitRequest) -> Any:
    """Active aspects from transiting planets to the natal chart on a given date."""
    from fluctara.cosmic.astrology import all_positions
    from fluctara.cosmic.transits import compute_transits

    natal_dt = _birth_moment(req.year, req.month, req.day, req.hour)
    transit_dt = _birth_moment(
        req.transit_year, req.transit_month, req.transit_day, req.transit_hour
    )
    natal = all_positions(natal_dt)
    found = compute_transits(natal, transit_dt, req.orb_factor)
    return {
        "natal_datetime": natal_dt.isoformat(),
        "transit_datetime": transit_dt.isoformat(),
        "transits": [
            {
                "transiting": t.transiting_planet.value,
                "natal": t.natal_planet.value,
                "aspect": t.aspect_type,
                "orb": t.orb,
                "applying": t.applying,
                "days_to_exact": t.days_to_exact,
                "strength": t.strength,
            }
            for t in found
        ],
        "disclaimer": _DISCLAIMER,
    }


@router.get("/positions")
def current_positions() -> Any:
    """Return current ecliptic longitudes of the planets at the present instant."""
    return {"positions": _lazy_astro().current_positions()}


@router.get("/fixed-stars")
def fixed_star_conjunctions(
    orb: float = Query(1.5, ge=0.0, le=180.0, allow_inf_nan=False),
) -> Any:
    """Planets currently conjunct a fixed star within ``orb`` degrees."""
    from datetime import UTC, datetime

    from fluctara.cosmic.astrology import all_positions

    now = datetime.now(UTC)
    return {"conjunctions": _lazy_astro().fixed_star_conjunctions(all_positions(now), now, orb)}


@router.get("/catalogue/bodies")
def catalogue_bodies(body_type: str | None = None, scale: str | None = None) -> Any:
    """Return extended catalogue bodies, optionally filtered by type and/or scale.

    Ecliptic longitudes are computed from each body's J2000 equatorial
    coordinates, unlike the static ``/api/v3/cosmic`` compatibility surface.
    """
    cat = _lazy_catalogue()
    bodies = list(cat.get_all_bodies().values())
    if body_type is not None:
        try:
            wanted_type = CosmicBodyType(body_type)
        except ValueError as exc:
            raise HTTPException(400, f"Invalid body type: {body_type}") from exc
        bodies = [b for b in bodies if b.body_type == wanted_type]
    if scale is not None:
        try:
            wanted_scale = CosmicScale(scale)
        except ValueError as exc:
            raise HTTPException(400, f"Invalid scale: {scale}") from exc
        bodies = [b for b in bodies if b.scale == wanted_scale]
    return {
        "count": len(bodies),
        "bodies": [_catalogue_body_payload(b) for b in bodies],
        "disclaimer": _DISCLAIMER,
    }


@router.get("/catalogue/body/{key}")
def catalogue_body(key: str) -> Any:
    """Return a single extended-catalogue body with its computed ecliptic position."""
    body = _lazy_catalogue().get_body(key)
    if body is None:
        raise HTTPException(404, f"Unknown cosmic body: {key}")
    return _catalogue_body_payload(body)


@router.get("/catalogue/provenance/schema")
def catalogue_provenance_schema() -> Any:
    """Versioned JSON Schemas for typed cosmic sources and records."""
    return cosmic_schema_bundle()


@router.get("/catalogue/provenance/sources")
def catalogue_provenance_sources(layer: CosmicDataLayer | None = None) -> Any:
    """Cosmic source custody, licence, freshness, and evidence-layer declarations."""
    sources = _lazy_provenance_store().list_sources(layer)
    return {
        "count": len(sources),
        "sources": [source.model_dump(mode="json") for source in sources],
    }


@router.get("/catalogue/provenance/records")
def catalogue_provenance_records(
    layer: CosmicDataLayer | None = None, subject_id: str | None = None
) -> Any:
    """Typed cosmic records filtered by evidence layer and/or catalogue subject."""
    records = _lazy_provenance_store().list_records(layer=layer, subject_id=subject_id)
    return {
        "count": len(records),
        "records": [record.model_dump(mode="json") for record in records],
    }


@router.get("/catalogue/provenance/records/{record_id}")
def catalogue_provenance_record(record_id: str) -> Any:
    """One typed cosmic record by stable identifier, or HTTP 404 when absent."""
    record = _lazy_provenance_store().get_record(record_id)
    if record is None:
        raise HTTPException(404, f"Unknown cosmic provenance record: {record_id}")
    return record.model_dump(mode="json")


@router.get("/sonification/schema")
def sonification_schema() -> dict[str, Any]:
    """Return discoverable data-to-sonification request and IR schemas."""
    return sonification_schema_bundle()


@router.post("/sonification/compile")
def compile_sonification_audition(
    request: SonificationCompileRequest,
    user_id: UserId,
) -> Response:
    """Return a bounded quality-gated audition package without physical output."""
    del user_id
    from fluctara.api.v1.audio import ENGINE_UNAVAILABLE
    from fluctara.audio.quality import AudioQualityViolation

    try:
        package = compile_sonification(request)
    except AudioQualityViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=refusal_detail(exc, "Unable to compile this sonification")
        ) from None
    except SonificationRenderError as exc:
        # Renderer diagnostics name native internals; the caller reads a fixed sentence.
        logger.warning("sonification render unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=ENGINE_UNAVAILABLE) from None
    return Response(
        content=package.archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": "attachment; filename=fluctara-sonification-audition.zip",
            "X-Fluctara-Sonification-Passport-SHA256": str(package.passport["passport_sha256"]),
            "X-Fluctara-Sonification-Package-SHA256": package.archive_sha256,
            "X-Fluctara-Sonification-Authority": "representation-only",
        },
    )


@router.get("/catalogue/metronome")
def catalogue_metronome() -> Any:
    """Pulsar rotation frequencies and harmonics inside the 0.5–100 Hz display band."""
    return {
        "frequencies": _lazy_catalogue().get_cosmic_metronome_frequencies(),
        "data_layer": CosmicDataLayer.ASTRONOMICAL_CATALOGUE,
        "disclaimer": "Physical timing references; no biological effect is implied.",
    }


@router.get("/catalogue/zodiac")
def catalogue_zodiac() -> Any:
    """Catalogue bodies binned by zodiac sign from their computed ecliptic longitudes."""
    return {"positions": _lazy_catalogue().get_zodiac_positions(), "disclaimer": _DISCLAIMER}


@router.get("/catalogue/statistics")
def catalogue_statistics() -> Any:
    """Catalogue counts by body type and by structural scale."""
    return _lazy_catalogue().get_statistics()


@router.get("/catalogue/galactic-position")
def catalogue_galactic_position() -> Any:
    """Return the Sun's approximate position within the galaxy."""
    return _lazy_catalogue().galactic_position()
