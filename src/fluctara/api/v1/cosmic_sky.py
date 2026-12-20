# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic Sky
"""Sky, natal chart, transit and lunation routes of the COSMIC observatory.

Every moment is an offset-qualified ISO 8601 datetime between 1000-01-01 and 2999-12-31, so a
birth time never silently loses its time zone. Every response carries the ephemeris record of
the positions behind it and the experimental disclaimer: the positions are astronomy, the
astrological layer is cultural tradition, and neither is evidence for any effect on people.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, Self

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from fluctara.cosmic.astrology import position_series
from fluctara.cosmic.ephemeris_records import position_records
from fluctara.cosmic.provenance import CosmicRecord
from fluctara.cosmic.sky import (
    HouseSystem,
    LunationCalendar,
    SkySnapshot,
    lunation_calendar,
    sky_snapshot,
)
from fluctara.cosmic.tradition import TRADITION_DISCLAIMER
from fluctara.cosmic.transits import compute_transits
from fluctara.refusals import RequestRefusal

DISCLAIMER = TRADITION_DISCLAIMER
EARLIEST_MOMENT = datetime(1000, 1, 1, tzinfo=UTC)
LATEST_MOMENT = datetime(2999, 12, 31, 23, 59, 59, tzinfo=UTC)
MAX_LUNATION_DAYS = 366

router = APIRouter(prefix="/api/v1/cosmic", tags=["cosmic (experimental)"])

Latitude = Annotated[float, Field(ge=-90.0, le=90.0, allow_inf_nan=False)]
Longitude = Annotated[float, Field(ge=-180.0, le=180.0, allow_inf_nan=False)]
HouseSystemName = Literal["whole_sign", "equal", "placidus"]
ChartHouseSystemName = Literal["whole_sign", "equal", "placidus", "porphyry"]


def _within_span(moment: datetime, field: str) -> datetime:
    """Reject moments outside the supported span with a message naming ``field``."""
    if not EARLIEST_MOMENT <= moment <= LATEST_MOMENT:
        raise RequestRefusal(f"{field} must lie between 1000-01-01 and 2999-12-31 UTC")
    return moment


class EphemerisRecord(BaseModel):
    """Which ephemeris produced the positions (see ``fluctara.cosmic.ephemeris``)."""

    source: Literal["jpl_spk", "approximate"]
    kernel: str
    extrapolated_bodies: list[str]


class BodyModel(BaseModel):
    """One body with its typed position record and separate traditional interpretation."""

    body: str
    longitude: float
    sign: str
    degree_in_sign: float
    speed: float
    retrograde: bool
    house: int | None
    dignity: str | None
    record: CosmicRecord


class AspectModel(BaseModel):
    """An aspect within orb; ``applying`` means the orb is shrinking."""

    body1: str
    body2: str
    aspect: str
    orb: float
    applying: bool
    strength: float


class MoonModel(BaseModel):
    """Lunar phase from the Moon's elongation east of the Sun."""

    elongation: float
    illumination: float
    phase_name: str
    waxing: bool


class HouseModel(BaseModel):
    """A house cusp."""

    number: int
    cusp: float
    sign: str


class ArabicPartModel(BaseModel):
    """A traditional Lot and its location."""

    key: str
    name: str
    formula: str
    longitude: float
    sign: str
    degree_in_sign: float
    meaning: str


class PlaceModel(BaseModel):
    """Angles, houses and Lots of a chart cast for a place.

    ``house_system`` is the division used; a Placidus request within the polar circles uses
    ``porphyry``, and ``requested_house_system`` keeps what was asked for.
    """

    latitude: float
    longitude: float
    house_system: ChartHouseSystemName
    requested_house_system: ChartHouseSystemName
    ascendant: float
    midheaven: float
    houses: list[HouseModel]
    arabic_parts: list[ArabicPartModel]


class FixedStarModel(BaseModel):
    """A body within 1.5° of a fixed star precessed to the moment."""

    star: str
    body: str
    orb: float
    star_longitude: float
    nature: str
    meaning: str


class SkyResponse(BaseModel):
    """A sky or chart snapshot."""

    moment: datetime
    bodies: list[BodyModel]
    aspects: list[AspectModel]
    patterns: list[str]
    moon: MoonModel
    fixed_stars: list[FixedStarModel]
    place: PlaceModel | None
    ephemeris: EphemerisRecord
    disclaimer: str


class NatalRequest(BaseModel):
    """Birth moment with its UTC offset, and birthplace."""

    model_config = ConfigDict(extra="forbid")

    moment: AwareDatetime
    latitude: Latitude
    longitude: Longitude
    house_system: HouseSystemName = "placidus"
    include_minor: bool = True

    @model_validator(mode="after")
    def _moment_in_span(self) -> Self:
        """Keep the birth moment inside the supported span."""
        _within_span(self.moment, "moment")
        return self


class TransitRequest(BaseModel):
    """Birth moment and the moment whose moving bodies aspect the natal chart."""

    model_config = ConfigDict(extra="forbid")

    natal_moment: AwareDatetime
    transit_moment: AwareDatetime
    orb_factor: float = Field(default=1.0, gt=0.0, le=2.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _moments_in_span(self) -> Self:
        """Keep both moments inside the supported span."""
        _within_span(self.natal_moment, "natal_moment")
        _within_span(self.transit_moment, "transit_moment")
        return self


class TransitModel(BaseModel):
    """A transiting body in aspect to a natal body."""

    transiting: str
    natal: str
    aspect: str
    orb: float
    applying: bool
    days_to_exact: float
    strength: float
    transit_longitude: float
    natal_longitude: float


class TransitsResponse(BaseModel):
    """Transit contacts and typed positions for both calculated moments."""

    natal_moment: datetime
    transit_moment: datetime
    transits: list[TransitModel]
    natal_ephemeris: EphemerisRecord
    transit_ephemeris: EphemerisRecord
    natal_records: list[CosmicRecord]
    transit_records: list[CosmicRecord]
    disclaimer: str


class LunationModel(BaseModel):
    """A principal lunar phase and its exact moment in UTC."""

    kind: Literal["new_moon", "first_quarter", "full_moon", "last_quarter"]
    moment: datetime


class LunationsResponse(BaseModel):
    """Principal lunar phases within a window."""

    start: datetime
    end: datetime
    lunations: list[LunationModel]
    ephemeris: EphemerisRecord
    disclaimer: str


def _ephemeris(source: str, kernel: str, extrapolated: tuple[str, ...]) -> EphemerisRecord:
    """Ephemeris record from a series' provenance fields."""
    return EphemerisRecord.model_validate(
        {"source": source, "kernel": kernel, "extrapolated_bodies": list(extrapolated)}
    )


def _sky_response(snapshot: SkySnapshot) -> SkyResponse:
    """Serialise a snapshot."""
    place = snapshot.place
    records = position_records(
        snapshot.moment,
        {placement.position.planet: placement.position for placement in snapshot.placements},
        snapshot.source,
        snapshot.kernel,
        snapshot.extrapolated,
    )
    return SkyResponse(
        moment=snapshot.moment,
        bodies=[
            BodyModel(
                body=placement.position.planet.value,
                longitude=placement.position.longitude,
                sign=placement.position.sign.value,
                degree_in_sign=placement.position.degree_in_sign,
                speed=placement.position.speed,
                retrograde=placement.position.retrograde,
                house=placement.house,
                dignity=placement.dignity,
                record=records[placement.position.planet],
            )
            for placement in snapshot.placements
        ],
        aspects=[
            AspectModel(
                body1=aspect.planet1.value,
                body2=aspect.planet2.value,
                aspect=aspect.aspect_type,
                orb=aspect.orb,
                applying=aspect.applying,
                strength=aspect.strength,
            )
            for aspect in snapshot.aspects
        ],
        patterns=list(snapshot.patterns),
        moon=MoonModel(
            elongation=snapshot.moon.elongation,
            illumination=snapshot.moon.illumination,
            phase_name=snapshot.moon.phase_name,
            waxing=snapshot.moon.waxing,
        ),
        fixed_stars=[
            FixedStarModel(
                star=contact["star"],
                body=contact["planet"],
                orb=contact["orb"],
                star_longitude=contact["longitude"],
                nature=contact["nature"],
                meaning=contact["meaning"],
            )
            for contact in snapshot.fixed_stars
        ],
        place=None
        if place is None
        else PlaceModel(
            latitude=place.latitude,
            longitude=place.longitude,
            house_system=place.house_system.value,
            requested_house_system=place.requested_house_system.value,
            ascendant=place.ascendant,
            midheaven=place.midheaven,
            houses=[
                HouseModel(number=house.number, cusp=house.cusp, sign=house.sign.value)
                for house in place.houses
            ],
            arabic_parts=[
                ArabicPartModel(
                    key=part.key,
                    name=part.name,
                    formula=part.formula,
                    longitude=part.longitude,
                    sign=part.sign.value,
                    degree_in_sign=part.degree_in_sign,
                    meaning=part.meaning,
                )
                for part in place.arabic_parts
            ],
        ),
        ephemeris=_ephemeris(snapshot.source, snapshot.kernel, snapshot.extrapolated),
        disclaimer=DISCLAIMER,
    )


@router.get("/sky", response_model=SkyResponse)
def sky(
    at: Annotated[AwareDatetime | None, Query()] = None,
    latitude: Annotated[float | None, Query(ge=-90.0, le=90.0, allow_inf_nan=False)] = None,
    longitude: Annotated[float | None, Query(ge=-180.0, le=180.0, allow_inf_nan=False)] = None,
    house_system: Annotated[HouseSystemName, Query()] = "whole_sign",
    include_minor: Annotated[bool, Query()] = True,
) -> SkyResponse:
    """Return the sky at ``at`` (default now); with ``latitude`` and ``longitude``, also houses.

    Latitude and longitude must be given together.
    """
    moment = at or datetime.now(UTC)
    try:
        _within_span(moment, "at")
    except RequestRefusal as exc:
        raise HTTPException(status_code=422, detail=exc.detail) from exc
    if (latitude is None) != (longitude is None):
        raise HTTPException(status_code=422, detail="latitude and longitude go together")
    place = (
        None
        if latitude is None or longitude is None
        else (latitude, longitude, HouseSystem(house_system))
    )
    return _sky_response(sky_snapshot(moment, place, include_minor))


@router.post("/natal", response_model=SkyResponse)
def natal_chart(req: NatalRequest) -> SkyResponse:
    """Natal chart for a birth moment with its offset and a birthplace."""
    place = (req.latitude, req.longitude, HouseSystem(req.house_system))
    return _sky_response(sky_snapshot(req.moment, place, req.include_minor))


@router.post("/natal/transits", response_model=TransitsResponse)
def natal_transits(req: TransitRequest) -> TransitsResponse:
    """Aspects from the bodies at ``transit_moment`` to the natal bodies."""
    natal = position_series([req.natal_moment])
    transit = position_series([req.transit_moment])
    contacts = compute_transits(natal.positions[0], req.transit_moment, req.orb_factor)
    natal_records = position_records(
        req.natal_moment, natal.positions[0], natal.source, natal.kernel, natal.extrapolated
    )
    transit_records = position_records(
        req.transit_moment,
        transit.positions[0],
        transit.source,
        transit.kernel,
        transit.extrapolated,
    )
    return TransitsResponse(
        natal_moment=req.natal_moment,
        transit_moment=req.transit_moment,
        transits=[
            TransitModel(
                transiting=contact.transiting_planet.value,
                natal=contact.natal_planet.value,
                aspect=contact.aspect_type,
                orb=contact.orb,
                applying=contact.applying,
                days_to_exact=contact.days_to_exact,
                strength=contact.strength,
                transit_longitude=contact.transit_longitude,
                natal_longitude=contact.natal_longitude,
            )
            for contact in contacts
        ],
        natal_ephemeris=_ephemeris(natal.source, natal.kernel, natal.extrapolated),
        transit_ephemeris=_ephemeris(transit.source, transit.kernel, transit.extrapolated),
        natal_records=list(natal_records.values()),
        transit_records=list(transit_records.values()),
        disclaimer=DISCLAIMER,
    )


def _lunations_response(calendar: LunationCalendar) -> LunationsResponse:
    """Serialise a lunation calendar."""
    return LunationsResponse(
        start=calendar.start,
        end=calendar.end,
        lunations=[
            LunationModel(kind=lunation.kind.value, moment=lunation.moment)
            for lunation in calendar.lunations
        ],
        ephemeris=_ephemeris(calendar.source, calendar.kernel, calendar.extrapolated),
        disclaimer=DISCLAIMER,
    )


@router.get("/lunations", response_model=LunationsResponse)
def lunations(
    start: Annotated[AwareDatetime, Query()],
    days: Annotated[int, Query(ge=1, le=MAX_LUNATION_DAYS)] = 30,
) -> LunationsResponse:
    """Return new moons, quarters and full moons from ``start`` over ``days`` days."""
    try:
        _within_span(start, "start")
        _within_span(start + timedelta(days=days), "start + days")
    except RequestRefusal as exc:
        raise HTTPException(status_code=422, detail=exc.detail) from exc
    return _lunations_response(lunation_calendar(start.astimezone(UTC), days))
