# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic
"""REST endpoints for cosmic geometry and astrology."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from datetime import datetime

from fluctara.cosmic.astrology import AstrologyCalculator
from fluctara.cosmic.catalogue import CosmicBodyType, CosmicCatalogue, get_catalogue
from fluctara.cosmic.geometry import CosmicGeometry, CosmicScale

_DISCLAIMER = (
    "Experimental/entertainment. Astrological interpretations are cultural tradition, "
    "not evidence-based science. Do not use for clinical decisions."
)

router = APIRouter(prefix="/api/v1/cosmic", tags=["cosmic (experimental)"])

_geo: CosmicGeometry | None = None
_astro: AstrologyCalculator | None = None


def _lazy_geo() -> CosmicGeometry:
    global _geo
    if _geo is None:
        _geo = CosmicGeometry()
    return _geo


def _lazy_catalogue() -> CosmicCatalogue:
    return get_catalogue()


def _lazy_astro() -> AstrologyCalculator:
    global _astro
    if _astro is None:
        _astro = AstrologyCalculator()
    return _astro


def _birth_moment(year: int, month: int, day: int, hour: float) -> datetime:
    """Build a birth/transit ``datetime``, answering 400 on an impossible moment.

    The request bounds hold ``month`` in 1–12 and ``day`` in 1–31, but they
    cannot reject a day that does not exist in that month (31 February) nor an
    out-of-range or non-finite ``hour``. ``datetime`` raises ``ValueError`` for
    a bad calendar date and either ``ValueError`` or ``OverflowError`` when the
    coerced hour is out of range or non-finite — all of which must surface as a
    400, never an unhandled 500.
    """
    from datetime import datetime

    try:
        return datetime(year, month, day, int(hour), int((hour % 1) * 60))
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid date/time: {exc}") from exc


class ChartRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    year: int
    month: int = Field(ge=1, le=12)
    day: int = Field(ge=1, le=31)
    hour: float = 12.0
    latitude: float = 0.0
    longitude: float = 0.0
    house_system: str = Field("whole_sign", pattern="^(whole_sign|equal|placidus)$")


class TransitRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    # Natal (birth) moment and place.
    year: int
    month: int = Field(ge=1, le=12)
    day: int = Field(ge=1, le=31)
    hour: float = 12.0
    latitude: float = 0.0
    longitude: float = 0.0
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
    """A single lean-catalogue body by key; an ``error`` field if the key is unknown."""
    body = _lazy_geo().get_body(name)
    if body is None:
        return {"error": f"Unknown body: {name}"}
    return {"name": body.name, "scale": body.scale, "freq_hz": body.frequency_hz}


@router.get("/alignments")
def get_alignments(ecliptic_lon: float = 0.0, orb: float = 5.0) -> Any:
    """Catalogue bodies conjunct the given ecliptic longitude within ``orb`` degrees."""
    return {"alignments": _lazy_geo().get_alignments(ecliptic_lon, orb)}


@router.get("/frequencies")
def get_frequency_mappings() -> Any:
    """The lean catalogue's ``body → frequency_hz`` entrainment table."""
    return {"mappings": _lazy_geo().get_frequency_mappings()}


@router.get("/pulsars/brainwave")
def pulsar_brainwave() -> Any:
    """Pulsar subharmonic frequencies that fall inside the 0.5–100 Hz brainwave band."""
    return {"frequencies": _lazy_geo().get_pulsar_brainwave_frequencies()}


@router.post("/chart")
def calculate_chart(req: ChartRequest) -> Any:
    """Full natal chart for a birth moment and place in the chosen house system.

    Accepts ``whole_sign``, ``equal`` or ``placidus``; the response echoes the
    house system used and carries the experimental-use disclaimer.
    """
    dt = _birth_moment(req.year, req.month, req.day, req.hour)
    chart = _lazy_astro().calculate_chart(
        dt, req.latitude, req.longitude, house_system=req.house_system
    )
    result = _lazy_astro().chart_to_dict(chart)
    result["house_system"] = req.house_system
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
    """Current ecliptic longitudes of the planets at the present instant."""
    return {"positions": _lazy_astro().current_positions()}


@router.get("/fixed-stars")
def fixed_star_conjunctions(orb: float = 1.5) -> Any:
    """Planets currently conjunct a fixed star within ``orb`` degrees."""
    from datetime import datetime

    from fluctara.cosmic.astrology import all_positions

    positions = all_positions(datetime.utcnow())
    return {"conjunctions": _lazy_astro().fixed_star_conjunctions(positions, orb)}


@router.get("/catalogue/bodies")
def catalogue_bodies(body_type: str | None = None, scale: str | None = None) -> Any:
    """Extended catalogue bodies, optionally filtered by type and/or scale.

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
        "bodies": [b.to_dict() for b in bodies],
        "disclaimer": _DISCLAIMER,
    }


@router.get("/catalogue/body/{key}")
def catalogue_body(key: str) -> Any:
    """A single extended-catalogue body with its computed ecliptic position."""
    body = _lazy_catalogue().get_body(key)
    if body is None:
        raise HTTPException(404, f"Unknown cosmic body: {key}")
    return body.to_dict()


@router.get("/catalogue/metronome")
def catalogue_metronome() -> Any:
    """Pulsar rotation frequencies and harmonics inside the brainwave band."""
    return {"frequencies": _lazy_catalogue().get_cosmic_metronome_frequencies()}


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
    """The Sun's approximate position within the galaxy."""
    return _lazy_catalogue().galactic_position()
