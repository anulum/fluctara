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
- Closed-form stub only — there is NO real ephemeris computation, NO
  precise astronomical positions, NO real galactic coordinate
  derivation. The catalogues are short representative tables of
  well-known objects with approximate coordinates.
- Astrology / cosmic-alignment routes have NO scientific validity
  beyond shape parity. The standalone bundles a `_DISCLAIMER` string
  about cultural-tradition vs evidence-based science; this compat
  shim adopts the same caveat.
- Frequency mappings derive from a fixed table — they are NOT
  computed from real pulsar rotation periods or stellar oscillation
  modes.
- Tests verify SHAPE only — they do NOT verify astronomical
  correctness.
- The fluctara `/api/v1/cosmic/*` router uses a real CosmicGeometry
  + AstrologyCalculator; this compat shim does NOT call them.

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
    STAR = "star"
    PLANET = "planet"
    MOON = "moon"
    GALAXY = "galaxy"
    CLUSTER = "cluster"
    SUPERCLUSTER = "supercluster"
    PULSAR = "pulsar"
    NEBULA = "nebula"


class CosmicScale(StrEnum):
    PLANETARY = "planetary"
    STELLAR = "stellar"
    GALACTIC = "galactic"
    SUPERCLUSTER = "supercluster"
    UNIVERSE = "universe"


# -----------------------------------------------------------------------------
# Static catalogues — concise representative tables
# -----------------------------------------------------------------------------


def _body(
    name: str,
    type_: str,
    scale: str,
    longitude: float,
    distance_ly: float,
    description: str,
) -> dict[str, Any]:
    return {
        "name": name,
        "type": type_,
        "scale": scale,
        "ecliptic_longitude": longitude,
        "distance_light_years": distance_ly,
        "description": description,
    }


_GALACTIC_FEATURES: dict[str, dict[str, Any]] = {
    "galactic_center": _body(
        "Galactic Center (Sagittarius A*)",
        "galaxy",
        "galactic",
        267.0,
        26_000.0,
        "Supermassive black hole at the centre of the Milky Way",
    ),
    "galactic_anticenter": _body(
        "Galactic Anticenter",
        "galaxy",
        "galactic",
        87.0,
        26_000.0,
        "Point opposite the galactic centre",
    ),
    "north_galactic_pole": _body(
        "North Galactic Pole",
        "galaxy",
        "galactic",
        180.0,
        0.0,
        "Direction perpendicular to the galactic plane (north)",
    ),
    "south_galactic_pole": _body(
        "South Galactic Pole",
        "galaxy",
        "galactic",
        0.0,
        0.0,
        "Direction perpendicular to the galactic plane (south)",
    ),
}

_LOCAL_GROUP: dict[str, dict[str, Any]] = {
    "andromeda": _body(
        "Andromeda Galaxy (M31)",
        "galaxy",
        "galactic",
        38.0,
        2_537_000.0,
        "Largest galaxy in the Local Group",
    ),
    "triangulum": _body(
        "Triangulum Galaxy (M33)",
        "galaxy",
        "galactic",
        50.0,
        2_730_000.0,
        "Third-largest galaxy in the Local Group",
    ),
    "lmc": _body(
        "Large Magellanic Cloud",
        "galaxy",
        "galactic",
        82.0,
        163_000.0,
        "Satellite galaxy of the Milky Way",
    ),
    "smc": _body(
        "Small Magellanic Cloud",
        "galaxy",
        "galactic",
        14.0,
        200_000.0,
        "Satellite galaxy of the Milky Way",
    ),
}

_STAR_CLUSTERS: dict[str, dict[str, Any]] = {
    "pleiades": _body(
        "Pleiades (Seven Sisters, M45)",
        "cluster",
        "stellar",
        60.0,
        444.0,
        "Famous open cluster in Taurus",
    ),
    "hyades": _body(
        "Hyades",
        "cluster",
        "stellar",
        65.0,
        153.0,
        "Nearest open cluster to the Sun",
    ),
    "beehive": _body(
        "Beehive Cluster (M44)",
        "cluster",
        "stellar",
        128.0,
        577.0,
        "Open cluster in Cancer",
    ),
}

_SUPERCLUSTERS: dict[str, dict[str, Any]] = {
    "virgo": _body(
        "Virgo Cluster",
        "supercluster",
        "supercluster",
        180.0,
        53_800_000.0,
        "Massive cluster of galaxies near the centre of Local Supercluster",
    ),
    "great_attractor": _body(
        "Great Attractor",
        "supercluster",
        "supercluster",
        220.0,
        250_000_000.0,
        "Gravitational anomaly pulling the Local Group at 600 km/s",
    ),
    "shapley": _body(
        "Shapley Supercluster",
        "supercluster",
        "supercluster",
        232.0,
        650_000_000.0,
        "Largest concentration of galaxies in the local universe",
    ),
    "laniakea": _body(
        "Laniakea Supercluster",
        "supercluster",
        "supercluster",
        200.0,
        260_000_000.0,
        "Home supercluster of the Milky Way",
    ),
}

_FIXED_STARS: dict[str, dict[str, Any]] = {
    "sirius": _body(
        "Sirius",
        "star",
        "stellar",
        104.0,
        8.6,
        "Brightest star in the night sky (Alpha Canis Majoris)",
    ),
    "vega": _body(
        "Vega",
        "star",
        "stellar",
        285.0,
        25.0,
        "Brightest star in Lyra (Alpha Lyrae)",
    ),
    "polaris": _body(
        "Polaris (North Star)",
        "star",
        "stellar",
        88.0,
        433.0,
        "Current pole star (Alpha Ursae Minoris)",
    ),
    "aldebaran": _body(
        "Aldebaran",
        "star",
        "stellar",
        69.0,
        65.0,
        "Eye of Taurus (Alpha Tauri) — Royal Watcher of the East",
    ),
    "regulus": _body(
        "Regulus",
        "star",
        "stellar",
        149.0,
        79.0,
        "Heart of Leo (Alpha Leonis) — Royal Watcher of the North",
    ),
    "antares": _body(
        "Antares",
        "star",
        "stellar",
        249.0,
        550.0,
        "Heart of Scorpio (Alpha Scorpii) — Royal Watcher of the West",
    ),
    "fomalhaut": _body(
        "Fomalhaut",
        "star",
        "stellar",
        333.0,
        25.0,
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
    frequency_hz = round(1000.0 / period_ms, 6) if period_ms > 0 else 0.0
    return {
        "name": name,
        "period_ms": period_ms,
        "frequency_hz": frequency_hz,
        "distance_light_years": distance_ly,
        "ecliptic_longitude": longitude,
        "description": description,
    }


_PULSARS: dict[str, dict[str, Any]] = {
    "crab_pulsar": _pulsar(
        "Crab Pulsar (PSR B0531+21)",
        33.4,
        6_500.0,
        84.0,
        "Pulsar at the heart of the Crab Nebula",
    ),
    "vela_pulsar": _pulsar(
        "Vela Pulsar (PSR B0833-45)",
        89.3,
        950.0,
        130.0,
        "Bright young pulsar in the Vela constellation",
    ),
    "geminga": _pulsar(
        "Geminga (PSR J0633+1746)",
        237.0,
        815.0,
        103.0,
        "Radio-quiet gamma-ray pulsar in Gemini",
    ),
    "millisecond_psr_b1937": _pulsar(
        "PSR B1937+21",
        1.557,
        3_600.0,
        307.0,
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
    return dict(_GALACTIC_FEATURES["galactic_center"])


@router.get("/galactic/features")
@router_v1.get("/galactic/features")
def list_galactic_features() -> dict[str, Any]:
    return {"features": list(_GALACTIC_FEATURES.values())}


@router.get("/galactic/position")
@router_v1.get("/galactic/position")
def get_earth_galactic_position() -> dict[str, Any]:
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
    return {
        "count": len(_LOCAL_GROUP),
        "galaxies": list(_LOCAL_GROUP.values()),
    }


@router.get("/galaxies/andromeda")
@router_v1.get("/galaxies/andromeda")
def get_andromeda_info() -> dict[str, Any]:
    return dict(_LOCAL_GROUP["andromeda"])


@router.get("/clusters")
@router_v1.get("/clusters")
def list_star_clusters() -> dict[str, Any]:
    return {
        "count": len(_STAR_CLUSTERS),
        "clusters": list(_STAR_CLUSTERS.values()),
    }


@router.get("/clusters/pleiades")
@router_v1.get("/clusters/pleiades")
def get_pleiades() -> dict[str, Any]:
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
    return dict(_STAR_CLUSTERS["hyades"])


@router.get("/superclusters")
@router_v1.get("/superclusters")
def list_superclusters() -> dict[str, Any]:
    return {
        "count": len(_SUPERCLUSTERS),
        "superclusters": list(_SUPERCLUSTERS.values()),
    }


@router.get("/superclusters/great-attractor")
@router_v1.get("/superclusters/great-attractor")
def get_great_attractor() -> dict[str, Any]:
    return dict(_SUPERCLUSTERS["great_attractor"])


# -----------------------------------------------------------------------------
# Stars (royal route MUST come before generic /stars/{name})
# -----------------------------------------------------------------------------


@router.get("/stars")
@router_v1.get("/stars")
def list_fixed_stars(royal_only: bool = Query(False)) -> dict[str, Any]:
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
    royal = [_FIXED_STARS[k] for k in _ROYAL_STAR_KEYS]
    return {
        "description": "The Four Royal Stars - Guardians of the Sky",
        "stars": royal,
    }


@router.get("/stars/{name}")
@router_v1.get("/stars/{name}")
def get_star_info(name: str) -> dict[str, Any]:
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
    return {
        "count": len(_PULSARS),
        "pulsars": list(_PULSARS.values()),
    }


@router.get("/pulsars/frequencies")
@router_v1.get("/pulsars/frequencies")
def get_pulsar_frequencies() -> dict[str, Any]:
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
    return {
        "positions": _zodiac_positions(),
        "disclaimer": _DISCLAIMER,
    }


@router.get("/zodiac/{sign}")
def get_bodies_in_sign(sign: str) -> dict[str, Any]:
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
