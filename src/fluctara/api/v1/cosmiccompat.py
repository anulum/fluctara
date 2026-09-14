# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic Geometry Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v3/cosmic/* routes.

Mirrors the contract surface of CCW Standalone
`add_cosmic_geometry_endpoints.py` — cosmic body catalogue, galactic
features, local-group galaxies, star clusters, superclusters, fixed
stars, pulsars, alignments, frequency mappings, and zodiac positions.

**Caveats (lead first):**
- Short representative tables of well-known objects. Since 2026-09-14 their ecliptic
  longitudes (J2000, rounded to 0.01°) and distances come from
  :mod:`fluctara.cosmic.catalogue`, whose coordinates were checked against SIMBAD; before,
  they were hand-typed constants up to 300° wrong (the Large Magellanic Cloud stood at 82°
  instead of 312°). There is still no ephemeris of date here.
- Astrology / cosmic-alignment routes have NO scientific validity
  beyond shape parity. The standalone bundles a `_DISCLAIMER` string
  about cultural-tradition vs evidence-based science; this compat
  shim adopts the same caveat.
- Frequency mappings derive from a fixed table — they are NOT
  computed from real pulsar rotation periods or stellar oscillation
  modes.
- Tests pin the shared positions to the catalogue; the catalogue's own tests pin it to SIMBAD.
- The fluctara `/api/v1/cosmic/*` router uses CosmicGeometry and AstrologyCalculator; this
  shim uses only the catalogue.

**Contract-locked American spellings:** the URL paths
`/galactic/center`, `/superclusters/great-attractor`, and
`/alignments/galactic-center` use American spelling because they
MUST match the standalone /api/v3/cosmic contract exactly. Internal
helpers and prose comments use British (`centre`).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from fluctara.cosmic.catalogue import ALL_BODIES, PULSAR_TIMINGS
from fluctara.cosmic.geometry import EquatorialCoord, equatorial_to_ecliptic

router = APIRouter(prefix="/api/v3/cosmic", tags=["cosmic-geometry"])
router_v1 = APIRouter(prefix="/api/v1/cosmic", tags=["cosmic-geometry"])


_DISCLAIMER = (
    "Experimental/entertainment. Astrological interpretations are "
    "cultural tradition, not evidence-based science. Do not use for "
    "clinical decisions."
)


# -----------------------------------------------------------------------------
# Enums — match standalone cosmic_geometry module
# -----------------------------------------------------------------------------


class CosmicBodyType(StrEnum):
    """Body types of the standalone contract."""

    STAR = "star"
    PLANET = "planet"
    MOON = "moon"
    GALAXY = "galaxy"
    CLUSTER = "cluster"
    SUPERCLUSTER = "supercluster"
    PULSAR = "pulsar"
    NEBULA = "nebula"


class CosmicScale(StrEnum):
    """Scales of the standalone contract."""

    PLANETARY = "planetary"
    STELLAR = "stellar"
    GALACTIC = "galactic"
    SUPERCLUSTER = "supercluster"
    UNIVERSE = "universe"


# -----------------------------------------------------------------------------
# Catalogues — positions and distances from the COSMIC catalogue
# -----------------------------------------------------------------------------


def _body(
    name: str,
    type_: str,
    scale: str,
    longitude: float,
    distance_ly: float,
    description: str,
) -> dict[str, Any]:
    """One body in the standalone contract shape."""
    return {
        "name": name,
        "type": type_,
        "scale": scale,
        "ecliptic_longitude": longitude,
        "distance_light_years": distance_ly,
        "description": description,
    }


def _catalogued(
    catalogue_key: str, name: str, type_: str, scale: str, description: str
) -> dict[str, Any]:
    """A contract body whose longitude and distance come from :mod:`fluctara.cosmic.catalogue`.

    The longitude is the J2000 ecliptic longitude computed from the catalogue's equatorial
    coordinates, rounded to 0.01°; a body without a distance reports 0.0 as the standalone did.
    """
    body = ALL_BODIES[catalogue_key]
    longitude = equatorial_to_ecliptic(body.equatorial).longitude
    return _body(name, type_, scale, round(longitude, 2), body.distance_ly or 0.0, description)


_GALACTIC_FEATURES: dict[str, dict[str, Any]] = {
    "galactic_center": _catalogued(
        "galactic_center",
        "Galactic Center (Sagittarius A*)",
        "galaxy",
        "galactic",
        "Supermassive black hole at the centre of the Milky Way",
    ),
    "galactic_anticenter": _catalogued(
        "galactic_anticenter",
        "Galactic Anticenter",
        "galaxy",
        "galactic",
        "Point opposite the galactic centre",
    ),
    "north_galactic_pole": _catalogued(
        "galactic_north_pole",
        "North Galactic Pole",
        "galaxy",
        "galactic",
        "Direction perpendicular to the galactic plane (north)",
    ),
    "south_galactic_pole": _catalogued(
        "galactic_south_pole",
        "South Galactic Pole",
        "galaxy",
        "galactic",
        "Direction perpendicular to the galactic plane (south)",
    ),
}

_LOCAL_GROUP: dict[str, dict[str, Any]] = {
    "andromeda": _catalogued(
        "andromeda",
        "Andromeda Galaxy (M31)",
        "galaxy",
        "galactic",
        "Largest galaxy in the Local Group",
    ),
    "triangulum": _catalogued(
        "triangulum",
        "Triangulum Galaxy (M33)",
        "galaxy",
        "galactic",
        "Third-largest galaxy in the Local Group",
    ),
    "lmc": _catalogued(
        "large_magellanic_cloud",
        "Large Magellanic Cloud",
        "galaxy",
        "galactic",
        "Satellite galaxy of the Milky Way",
    ),
    "smc": _catalogued(
        "small_magellanic_cloud",
        "Small Magellanic Cloud",
        "galaxy",
        "galactic",
        "Satellite galaxy of the Milky Way",
    ),
}

_STAR_CLUSTERS: dict[str, dict[str, Any]] = {
    "pleiades": _catalogued(
        "pleiades",
        "Pleiades (Seven Sisters, M45)",
        "cluster",
        "stellar",
        "Famous open cluster in Taurus",
    ),
    "hyades": _catalogued(
        "hyades",
        "Hyades",
        "cluster",
        "stellar",
        "Nearest open cluster to the Sun",
    ),
    "beehive": _catalogued(
        "beehive",
        "Beehive Cluster (M44)",
        "cluster",
        "stellar",
        "Open cluster in Cancer",
    ),
}

_SUPERCLUSTERS: dict[str, dict[str, Any]] = {
    "virgo": _catalogued(
        "virgo_cluster_center",
        "Virgo Cluster",
        "supercluster",
        "supercluster",
        "Massive cluster of galaxies near the centre of Local Supercluster",
    ),
    "great_attractor": _catalogued(
        "great_attractor",
        "Great Attractor",
        "supercluster",
        "supercluster",
        "Gravitational anomaly pulling the Local Group at 600 km/s",
    ),
    "shapley": _catalogued(
        "shapley_supercluster",
        "Shapley Supercluster",
        "supercluster",
        "supercluster",
        "Largest concentration of galaxies in the local universe",
    ),
    "laniakea": _catalogued(
        "laniakea_center",
        "Laniakea Supercluster",
        "supercluster",
        "supercluster",
        "Home supercluster of the Milky Way",
    ),
}

_FIXED_STARS: dict[str, dict[str, Any]] = {
    "sirius": _catalogued(
        "sirius",
        "Sirius",
        "star",
        "stellar",
        "Brightest star in the night sky (Alpha Canis Majoris)",
    ),
    "vega": _catalogued(
        "vega",
        "Vega",
        "star",
        "stellar",
        "Brightest star in Lyra (Alpha Lyrae)",
    ),
    "polaris": _catalogued(
        "polaris",
        "Polaris (North Star)",
        "star",
        "stellar",
        "Current pole star (Alpha Ursae Minoris)",
    ),
    "aldebaran": _catalogued(
        "aldebaran",
        "Aldebaran",
        "star",
        "stellar",
        "Eye of Taurus (Alpha Tauri) — Royal Watcher of the East",
    ),
    "regulus": _catalogued(
        "regulus",
        "Regulus",
        "star",
        "stellar",
        "Heart of Leo (Alpha Leonis) — Royal Watcher of the North",
    ),
    "antares": _catalogued(
        "antares",
        "Antares",
        "star",
        "stellar",
        "Heart of Scorpio (Alpha Scorpii) — Royal Watcher of the West",
    ),
    "fomalhaut": _catalogued(
        "fomalhaut",
        "Fomalhaut",
        "star",
        "stellar",
        "Mouth of the Fish (Alpha Piscis Austrini) — Royal Watcher of the South",
    ),
}

_ROYAL_STAR_KEYS: list[str] = ["aldebaran", "regulus", "antares", "fomalhaut"]


def _pulsar(
    name: str,
    period_ms: float,
    distance_ly: float,
    longitude: float,
    description: str,
) -> dict[str, Any]:
    """One pulsar in the standalone contract shape; frequency is ``1000 / period_ms``."""
    return {
        "name": name,
        "period_ms": period_ms,
        "frequency_hz": round(1000.0 / period_ms, 6),
        "distance_light_years": distance_ly,
        "ecliptic_longitude": longitude,
        "description": description,
    }


def _catalogued_pulsar(key: str, description: str) -> dict[str, Any]:
    """A pulsar whose position and distance come from the catalogue and timing from its table."""
    body = ALL_BODIES[key]
    timing = PULSAR_TIMINGS[key]
    longitude = equatorial_to_ecliptic(body.equatorial).longitude
    return _pulsar(
        timing.name, timing.period_ms, body.distance_ly or 0.0, round(longitude, 2), description
    )


def _positioned_pulsar(
    name: str,
    period_ms: float,
    distance_ly: float,
    ra_hours: float,
    dec_degrees: float,
    description: str,
) -> dict[str, Any]:
    """A pulsar outside the catalogue, placed from its SIMBAD J2000 coordinates."""
    longitude = equatorial_to_ecliptic(EquatorialCoord(ra_hours, dec_degrees)).longitude
    return _pulsar(name, period_ms, distance_ly, round(longitude, 2), description)


# Geminga and PSR B1937+21: SIMBAD J2000 positions and ATNF Pulsar Catalogue v2.6.1 periods and
# distances (queried 2026-09-14). Geminga's distance is from its parallax (250 pc).
_PULSARS: dict[str, dict[str, Any]] = {
    "crab_pulsar": _catalogued_pulsar("crab_pulsar", "Pulsar at the heart of the Crab Nebula"),
    "vela_pulsar": _catalogued_pulsar(
        "vela_pulsar", "Bright young pulsar in the Vela constellation"
    ),
    "geminga": _positioned_pulsar(
        "Geminga (PSR J0633+1746)",
        237.099,
        815.0,
        6.565043,
        17.770253,
        "Radio-quiet gamma-ray pulsar in Gemini",
    ),
    "millisecond_psr_b1937": _positioned_pulsar(
        "PSR B1937+21",
        1.558,
        11_400.0,
        19.660711,
        21.583093,
        "First millisecond pulsar discovered (1982)",
    ),
}

_ZODIAC_SIGNS: list[str] = [
    "Aries",
    "Taurus",
    "Gemini",
    "Cancer",
    "Leo",
    "Virgo",
    "Libra",
    "Scorpio",
    "Sagittarius",
    "Capricorn",
    "Aquarius",
    "Pisces",
]


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _all_bodies() -> dict[str, dict[str, Any]]:
    bodies: dict[str, dict[str, Any]] = {}
    bodies.update(_GALACTIC_FEATURES)
    bodies.update(_LOCAL_GROUP)
    bodies.update(_STAR_CLUSTERS)
    bodies.update(_SUPERCLUSTERS)
    bodies.update(_FIXED_STARS)
    return bodies


def _zodiac_sign_for_longitude(longitude: float) -> str:
    return _ZODIAC_SIGNS[int(longitude // 30) % 12]


def _classify_band(frequency_hz: float) -> str:
    if frequency_hz < 0.5:
        return "sub_delta"
    if frequency_hz < 4.0:
        return "delta"
    if frequency_hz < 8.0:
        return "theta"
    if frequency_hz < 13.0:
        return "alpha"
    if frequency_hz < 30.0:
        return "beta"
    if frequency_hz <= 100.0:
        return "gamma"
    return "audible"


def _frequency_mappings() -> dict[str, float]:
    """Static frequency table — closed-form stub, NOT real cosmic data."""
    return {
        "schumann": 7.83,
        "schumann_2nd": 14.3,
        "schumann_3rd": 20.8,
        "schumann_delta": 2.5,
        "earth_orbit": 0.000_000_031,
        "moon_orbit": 0.000_000_000_4,
        "galactic_year": 0.000_000_000_001,
        "crab_pulsar": _PULSARS["crab_pulsar"]["frequency_hz"],
        "vela_pulsar": _PULSARS["vela_pulsar"]["frequency_hz"],
        "millisecond_psr": _PULSARS["millisecond_psr_b1937"]["frequency_hz"],
        "sirius_orbit": 0.0001,
        "andromeda_radial": 0.05,
        "gamma_resonance": 40.0,
    }


# -----------------------------------------------------------------------------
# Routes — stats / catalogue / bodies
# -----------------------------------------------------------------------------


@router.get("/stats")
@router_v1.get("/stats")
def get_cosmic_stats() -> dict[str, Any]:
    """Counts of the bodies in each standalone table."""
    return {
        "total_bodies": len(_all_bodies()),
        "galactic_features": len(_GALACTIC_FEATURES),
        "local_group_galaxies": len(_LOCAL_GROUP),
        "star_clusters": len(_STAR_CLUSTERS),
        "superclusters": len(_SUPERCLUSTERS),
        "fixed_stars": len(_FIXED_STARS),
        "pulsars": len(_PULSARS),
        "disclaimer": _DISCLAIMER,
    }


@router.get("/catalogue")
@router_v1.get("/catalogue")
def get_full_catalogue() -> dict[str, Any]:
    """Every standalone table, with the fixed frequency mappings."""
    return {
        "galactic_features": list(_GALACTIC_FEATURES.values()),
        "local_group": list(_LOCAL_GROUP.values()),
        "star_clusters": list(_STAR_CLUSTERS.values()),
        "superclusters": list(_SUPERCLUSTERS.values()),
        "fixed_stars": list(_FIXED_STARS.values()),
        "pulsars": list(_PULSARS.values()),
        "frequency_mappings": _frequency_mappings(),
        "disclaimer": _DISCLAIMER,
    }


@router.get("/bodies")
def list_all_bodies(
    body_type: str | None = Query(None),
    scale: str | None = Query(None),
) -> dict[str, Any]:
    """Bodies of every table, optionally filtered by type and scale (400 for unknown values)."""
    if body_type is not None:
        try:
            CosmicBodyType(body_type)
        except ValueError as exc:
            raise HTTPException(400, f"Invalid body type: {body_type}") from exc
    if scale is not None:
        try:
            CosmicScale(scale)
        except ValueError as exc:
            raise HTTPException(400, f"Invalid scale: {scale}") from exc
    bodies = list(_all_bodies().values())
    if body_type is not None:
        bodies = [b for b in bodies if b["type"] == body_type]
    if scale is not None:
        bodies = [b for b in bodies if b["scale"] == scale]
    return {"count": len(bodies), "bodies": bodies}


@router.get("/body/{name}")
def get_cosmic_body(name: str) -> dict[str, Any]:
    """One body by key from any table; 404 when unknown."""
    bodies = _all_bodies()
    if name in bodies:
        return dict(bodies[name])
    # Case-insensitive fallback
    lower = name.lower()
    for key, body in bodies.items():
        if key.lower() == lower or body["name"].lower() == lower:
            return dict(body)
    raise HTTPException(404, f"Cosmic body not found: {name}")


# -----------------------------------------------------------------------------
# Galactic features
# -----------------------------------------------------------------------------


@router.get("/galactic/center")
@router_v1.get("/galactic/center")
def get_galactic_center() -> dict[str, Any]:
    """The galactic centre (Sagittarius A*)."""
    return dict(_GALACTIC_FEATURES["galactic_center"])


@router.get("/galactic/features")
@router_v1.get("/galactic/features")
def list_galactic_features() -> dict[str, Any]:
    """Galactic centre, anticentre and poles."""
    return {"features": list(_GALACTIC_FEATURES.values())}


@router.get("/galactic/position")
@router_v1.get("/galactic/position")
def get_earth_galactic_position() -> dict[str, Any]:
    """The Sun's fixed position in the galaxy (standalone summary values)."""
    return {
        "galactic_longitude_deg": 0.0,
        "galactic_latitude_deg": 0.0,
        "distance_from_center_kpc": 8.2,
        "spiral_arm": "Orion-Cygnus Arm",
        "local_bubble": "Local Interstellar Cloud",
    }


# -----------------------------------------------------------------------------
# Galaxies / clusters / superclusters
# -----------------------------------------------------------------------------


@router.get("/galaxies")
@router_v1.get("/galaxies")
def list_local_group_galaxies() -> dict[str, Any]:
    """Local Group galaxies."""
    return {
        "count": len(_LOCAL_GROUP),
        "galaxies": list(_LOCAL_GROUP.values()),
    }


@router.get("/galaxies/andromeda")
@router_v1.get("/galaxies/andromeda")
def get_andromeda_info() -> dict[str, Any]:
    """The Andromeda Galaxy."""
    return dict(_LOCAL_GROUP["andromeda"])


@router.get("/clusters")
@router_v1.get("/clusters")
def list_star_clusters() -> dict[str, Any]:
    """Star clusters."""
    return {
        "count": len(_STAR_CLUSTERS),
        "clusters": list(_STAR_CLUSTERS.values()),
    }


@router.get("/clusters/pleiades")
@router_v1.get("/clusters/pleiades")
def get_pleiades() -> dict[str, Any]:
    """The Pleiades."""
    base = dict(_STAR_CLUSTERS["pleiades"])
    base["seven_sisters"] = [
        "Alcyone",
        "Maia",
        "Electra",
        "Merope",
        "Taygeta",
        "Celaeno",
        "Sterope",
    ]
    return base


@router.get("/clusters/hyades")
@router_v1.get("/clusters/hyades")
def get_hyades() -> dict[str, Any]:
    """The Hyades."""
    return dict(_STAR_CLUSTERS["hyades"])


@router.get("/superclusters")
@router_v1.get("/superclusters")
def list_superclusters() -> dict[str, Any]:
    """Superclusters and supercluster reference points."""
    return {
        "count": len(_SUPERCLUSTERS),
        "superclusters": list(_SUPERCLUSTERS.values()),
    }


@router.get("/superclusters/great-attractor")
@router_v1.get("/superclusters/great-attractor")
def get_great_attractor() -> dict[str, Any]:
    """The Great Attractor (its core, the Norma Cluster)."""
    return dict(_SUPERCLUSTERS["great_attractor"])


# -----------------------------------------------------------------------------
# Stars (royal route MUST come before generic /stars/{name})
# -----------------------------------------------------------------------------


@router.get("/stars")
@router_v1.get("/stars")
def list_fixed_stars(royal_only: bool = Query(False)) -> dict[str, Any]:
    """Fixed stars, optionally only the four Royal Watchers."""
    if royal_only:
        royal = [_FIXED_STARS[k] for k in _ROYAL_STAR_KEYS]
        return {"count": len(royal), "stars": royal}
    return {
        "count": len(_FIXED_STARS),
        "stars": list(_FIXED_STARS.values()),
    }


@router.get("/stars/royal")
@router_v1.get("/stars/royal")
def get_royal_stars_endpoint() -> dict[str, Any]:
    """The four Royal Watchers."""
    royal = [_FIXED_STARS[k] for k in _ROYAL_STAR_KEYS]
    return {
        "description": "The Four Royal Stars - Guardians of the Sky",
        "stars": royal,
    }


@router.get("/stars/{name}")
@router_v1.get("/stars/{name}")
def get_star_info(name: str) -> dict[str, Any]:
    """One fixed star by key or name; 404 when unknown."""
    lower = name.lower()
    if lower in _FIXED_STARS:
        return dict(_FIXED_STARS[lower])
    for star in _FIXED_STARS.values():
        if lower in star["name"].lower():
            return dict(star)
    raise HTTPException(404, f"Star not found: {name}")


# -----------------------------------------------------------------------------
# Pulsars (frequencies route MUST come before generic /pulsars/{name})
# -----------------------------------------------------------------------------


@router.get("/pulsars")
@router_v1.get("/pulsars")
def list_pulsars() -> dict[str, Any]:
    """Pulsars with period, rotation frequency and position."""
    return {
        "count": len(_PULSARS),
        "pulsars": list(_PULSARS.values()),
    }


@router.get("/pulsars/frequencies")
@router_v1.get("/pulsars/frequencies")
def get_pulsar_frequencies() -> dict[str, Any]:
    """Rotation frequencies of the pulsars."""
    freqs = [p["frequency_hz"] for p in _PULSARS.values()]
    categorised = {
        "delta": [f for f in freqs if 0.5 <= f < 4],
        "theta": [f for f in freqs if 4 <= f < 8],
        "alpha": [f for f in freqs if 8 <= f < 13],
        "beta": [f for f in freqs if 13 <= f < 30],
        "gamma": [f for f in freqs if 30 <= f <= 100],
        "all": freqs,
    }
    return {
        "total_frequencies": len(freqs),
        "frequencies_by_band": categorised,
    }


@router.get("/pulsars/{name}")
def get_pulsar_info(name: str) -> dict[str, Any]:
    """One pulsar by key; 404 when unknown."""
    lower = name.lower()
    pulsar = _PULSARS.get(lower)
    if pulsar is None:
        raise HTTPException(404, f"Pulsar not found: {name}")
    return dict(pulsar)


# -----------------------------------------------------------------------------
# Alignments
# -----------------------------------------------------------------------------


def _check_alignments_at(longitude: float, orb: float) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for body in _all_bodies().values():
        delta = abs(body["ecliptic_longitude"] - longitude)
        # Wrap-around (e.g. 359° vs 1° → 2°)
        delta = min(delta, 360.0 - delta)
        if delta <= orb:
            matches.append(
                {
                    "body": body["name"],
                    "type": body["type"],
                    "longitude": body["ecliptic_longitude"],
                    "delta_deg": round(delta, 4),
                }
            )
    return matches


@router.get("/alignments")
def check_alignments(
    longitude: float = Query(..., ge=0, lt=360),
    orb: float = Query(2.0, ge=0.5, le=10),
) -> dict[str, Any]:
    """Bodies within ``orb`` degrees of an ecliptic longitude."""
    matches = _check_alignments_at(longitude, orb)
    return {
        "query_longitude": longitude,
        "orb": orb,
        "alignments_found": len(matches),
        "alignments": matches,
        "disclaimer": _DISCLAIMER,
    }


@router.get("/alignments/galactic-center")
def check_galactic_center_alignment(
    longitude: float = Query(..., ge=0, lt=360),
    orb: float = Query(3.0, ge=0.5, le=10),
) -> dict[str, Any]:
    """Whether a longitude lies within ``orb`` of the galactic centre."""
    galactic_center_lon = _GALACTIC_FEATURES["galactic_center"]["ecliptic_longitude"]
    delta = abs(galactic_center_lon - longitude)
    delta = min(delta, 360.0 - delta)
    if delta <= orb:
        return {
            "aligned": True,
            "alignment": {
                "body": "Galactic Center",
                "longitude": galactic_center_lon,
                "delta_deg": round(delta, 4),
                "orb": orb,
            },
            "disclaimer": _DISCLAIMER,
        }
    return {
        "aligned": False,
        "galactic_center_longitude": galactic_center_lon,
        "message": f"No alignment within {orb}° orb",
        "disclaimer": _DISCLAIMER,
    }


# -----------------------------------------------------------------------------
# Frequency mappings
# -----------------------------------------------------------------------------


@router.get("/frequencies")
def get_cosmic_frequencies() -> dict[str, Any]:
    """Fixed frequency mappings with their brainwave-band labels."""
    mappings = _frequency_mappings()
    by_band: dict[str, dict[str, float]] = {
        "sub_delta": {},
        "delta": {},
        "theta": {},
        "alpha": {},
        "beta": {},
        "gamma": {},
    }
    for name, freq in mappings.items():
        band = _classify_band(freq)
        if band == "audible":
            continue
        by_band[band][name] = freq
    return {
        "total_mappings": len(mappings),
        "all_mappings": mappings,
        "by_band": by_band,
    }


@router.get("/frequencies/{body_name}")
@router_v1.get("/frequencies/{body_name}")
def get_body_frequency(body_name: str) -> dict[str, Any]:
    """One fixed frequency mapping; 404 when unknown."""
    mappings = _frequency_mappings()
    lower = body_name.lower()
    if lower not in mappings:
        raise HTTPException(404, f"No frequency mapping for: {body_name}")
    freq = mappings[lower]
    return {
        "body": body_name,
        "frequency_hz": freq,
        "brainwave_band": _classify_band(freq),
    }


# -----------------------------------------------------------------------------
# Zodiac
# -----------------------------------------------------------------------------


def _zodiac_positions() -> dict[str, list[dict[str, Any]]]:
    positions: dict[str, list[dict[str, Any]]] = {sign: [] for sign in _ZODIAC_SIGNS}
    for body in _all_bodies().values():
        sign = _zodiac_sign_for_longitude(body["ecliptic_longitude"])
        positions[sign].append(
            {
                "name": body["name"],
                "type": body["type"],
                "longitude": body["ecliptic_longitude"],
            }
        )
    return positions


@router.get("/zodiac")
@router_v1.get("/zodiac")
def get_zodiac_positions() -> dict[str, Any]:
    """Bodies grouped by the tropical sign of their J2000 ecliptic longitude."""
    return {
        "positions": _zodiac_positions(),
        "disclaimer": _DISCLAIMER,
    }


@router.get("/zodiac/{sign}")
def get_bodies_in_sign(sign: str) -> dict[str, Any]:
    """Bodies whose J2000 ecliptic longitude lies in ``sign``; 400 for an unknown sign."""
    sign_title = sign.title()
    positions = _zodiac_positions()
    if sign_title not in positions:
        raise HTTPException(400, f"Invalid sign: {sign}")
    return {
        "sign": sign_title,
        "count": len(positions[sign_title]),
        "bodies": positions[sign_title],
        "disclaimer": _DISCLAIMER,
    }
