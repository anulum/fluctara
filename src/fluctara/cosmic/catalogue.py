# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic Catalogue
"""Extended cosmic body catalogue beyond the solar system.

The catalogue carries the galactic centre and anticentre, the galactic
poles, the Local Group galaxies, nearby open clusters and the Orion
nebula, the seven principal Pleiades, supercluster reference points, two
timed pulsars, and an extended fixed-star catalogue including the four
Royal Watchers. Each body stores its J2000 equatorial coordinates; the
ecliptic longitude — and therefore the zodiac sign used for binning — is
*computed* from those coordinates through
:func:`fluctara.cosmic.geometry.equatorial_to_ecliptic`, which runs on the
Rust path when the engine is built. This is the substantive difference
from the static ``/api/v3/cosmic`` compatibility shim, whose longitudes are
tabulated constants with no astronomical derivation.

Sources, checked 2026-09-14: equatorial coordinates and V magnitudes from SIMBAD (clusters at
their SIMBAD centres, the Pleiades members at the cluster's Gaia distance, the Great Attractor
at its core Norma Cluster ACO 3627 after Kraan-Korteweg et al. 1996, the Shapley Supercluster at
its core cluster ACO 3558, the Virgo Cluster at SIMBAD's cluster centre); pulsar timing from
the ATNF Pulsar Catalogue v2.6.1; galactic poles and anticentre from the IAU galactic frame. The
``zodiac_tradition`` property holds the J2000 tropical position computed from those coordinates;
the hand-written labels it replaced were up to 26° off. The Laniakea barycentre is not in SIMBAD
and remains unverified. Test fixture: ``tests/fixtures/cosmic/catalogue_sources_2026-09-14.json``.

The legacy frequency mappings assign an experimental audio-design value to
each body. They are not measured celestial emissions and do not establish an
entrainment or biological effect. The pulsar timing table is physically
distinct: it drives a cosmic-metronome view of rotation fundamentals and the
harmonics that land inside the 0.5–100 Hz display band.

Astrological interpretation is cultural tradition, not evidence-based
science. The catalogue is provided for the cosmic-map experience and the
audio-frequency mapping, not for clinical use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fluctara.cosmic.geometry import (
    CosmicScale,
    EclipticCoord,
    EquatorialCoord,
    equatorial_to_ecliptic,
)
from fluctara.first_use import made_once

_ZODIAC_SIGNS: tuple[str, ...] = (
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
)


class CosmicBodyType(StrEnum):
    """Physical classification of a catalogued body."""

    STAR = "star"
    STAR_CLUSTER = "star_cluster"
    GALAXY = "galaxy"
    GALACTIC_FEATURE = "galactic_feature"
    SUPERCLUSTER = "supercluster"
    PULSAR = "pulsar"
    NEBULA = "nebula"
    BLACK_HOLE = "black_hole"


@dataclass(frozen=True)
class CatalogueBody:
    """A cosmic body with J2000 equatorial coordinates and a frequency mapping.

    Attributes
    ----------
    key : str
        Stable lower-case identifier used for catalogue lookup.
    name : str
        Human-readable name, typically with the catalogue designation.
    body_type : CosmicBodyType
        Physical classification (:class:`CosmicBodyType`).
    scale : CosmicScale
        Structural scale (:class:`fluctara.cosmic.geometry.CosmicScale`).
    equatorial : EquatorialCoord
        Right ascension / declination at the J2000.0 epoch.
    distance_ly : float | None
        Distance in light years, when known.
    magnitude : float | None
        Apparent visual magnitude, when known.
    frequency_hz : float | None
        Legacy experimental audio-design value assigned to the body, in hertz;
        not a measured celestial emission or validated effect.
    description : str
        Short prose description.
    properties : dict[str, Any]
        Free-form attributes (zodiac tradition, royal-star flags, …).
    """

    key: str
    name: str
    body_type: CosmicBodyType
    scale: CosmicScale
    equatorial: EquatorialCoord
    distance_ly: float | None = None
    magnitude: float | None = None
    frequency_hz: float | None = None
    description: str = ""
    properties: dict[str, Any] = field(default_factory=dict)

    @property
    def ecliptic(self) -> EclipticCoord:
        """Ecliptic coordinates derived from the equatorial position."""
        return equatorial_to_ecliptic(self.equatorial)

    @property
    def zodiac_sign(self) -> str:
        """Zodiac sign of the computed ecliptic longitude."""
        return self.ecliptic.zodiac_sign

    def to_dict(self) -> dict[str, Any]:
        """Serialise the body and its derived ecliptic position to a mapping."""
        ecl = self.ecliptic
        return {
            "key": self.key,
            "name": self.name,
            "type": self.body_type.value,
            "scale": self.scale.value,
            "equatorial": {
                "ra_hours": self.equatorial.ra_hours,
                "ra_degrees": self.equatorial.ra_degrees,
                "dec_degrees": self.equatorial.dec_degrees,
            },
            "ecliptic_longitude": round(ecl.longitude, 4),
            "ecliptic_latitude": round(ecl.latitude, 4),
            "zodiac_sign": ecl.zodiac_sign,
            "degree_in_sign": round(ecl.degree_in_sign, 4),
            "distance_ly": self.distance_ly,
            "magnitude": self.magnitude,
            "frequency_hz": self.frequency_hz,
            "description": self.description,
            "properties": dict(self.properties),
        }


@dataclass(frozen=True)
class PulsarTiming:
    """Rotation timing for a pulsar used as a cosmic metronome.

    Attributes
    ----------
    key : str
        Stable lower-case identifier.
    name : str
        Human-readable name with the PSR designation.
    period_ms : float
        Rotation period in milliseconds.
    frequency_hz : float
        Rotation frequency in hertz (``1000 / period_ms``).
    period_derivative : float | None
        Spin-down rate (dimensionless, s/s), or ``None`` where it is not measured.
    age_years : float | None
        Characteristic age in years, when known.
    """

    key: str
    name: str
    period_ms: float
    frequency_hz: float
    period_derivative: float | None
    age_years: float | None = None

    def harmonics(self, count: int = 12) -> list[float]:
        """Return the first ``count`` rotation harmonics ``k · f`` (``k = 1…count``)."""
        return [self.frequency_hz * k for k in range(1, count + 1)]


def _body(
    key: str,
    name: str,
    body_type: CosmicBodyType,
    scale: CosmicScale,
    ra_hours: float,
    dec_degrees: float,
    *,
    distance_ly: float | None = None,
    magnitude: float | None = None,
    frequency_hz: float | None = None,
    description: str = "",
    properties: dict[str, Any] | None = None,
) -> CatalogueBody:
    return CatalogueBody(
        key=key,
        name=name,
        body_type=body_type,
        scale=scale,
        equatorial=EquatorialCoord(ra_hours, dec_degrees),
        distance_ly=distance_ly,
        magnitude=magnitude,
        frequency_hz=frequency_hz,
        description=description,
        properties=properties or {},
    )


# --- Galactic features ------------------------------------------------------

_GALACTIC_FEATURES: tuple[CatalogueBody, ...] = (
    _body(
        "galactic_center",
        "Galactic Centre (Sagittarius A*)",
        CosmicBodyType.BLACK_HOLE,
        CosmicScale.GALACTIC,
        17.761,
        -29.0078,
        distance_ly=26_000.0,
        frequency_hz=7.83,
        description="Supermassive black hole at the centre of the Milky Way",
        properties={"mass_solar": 4.154e6, "zodiac_tradition": "26° Sagittarius"},
    ),
    _body(
        "galactic_anticenter",
        "Galactic Anticentre",
        CosmicBodyType.GALACTIC_FEATURE,
        CosmicScale.GALACTIC,
        5.761,
        28.936,
        distance_ly=26_000.0,
        frequency_hz=14.1,
        description="Point opposite the galactic centre, towards Auriga/Gemini",
        properties={"zodiac_tradition": "26° Gemini"},
    ),
    _body(
        "galactic_north_pole",
        "Galactic North Pole",
        CosmicBodyType.GALACTIC_FEATURE,
        CosmicScale.GALACTIC,
        12.857,
        27.128,
        frequency_hz=20.3,
        description="North pole of the galactic coordinate system, in Coma Berenices",
        properties={"zodiac_tradition": "0° Libra"},
    ),
    _body(
        "galactic_south_pole",
        "Galactic South Pole",
        CosmicBodyType.GALACTIC_FEATURE,
        CosmicScale.GALACTIC,
        0.857,
        -27.128,
        frequency_hz=20.3,
        description="South pole of the galactic coordinate system, in Sculptor",
        properties={"zodiac_tradition": "0° Aries"},
    ),
)


# --- Local Group galaxies ---------------------------------------------------

_LOCAL_GROUP: tuple[CatalogueBody, ...] = (
    _body(
        "andromeda",
        "Andromeda Galaxy (M31)",
        CosmicBodyType.GALAXY,
        CosmicScale.LOCAL_GROUP,
        0.712,
        41.269,
        distance_ly=2_537_000.0,
        magnitude=3.44,
        frequency_hz=0.1,
        description="Largest galaxy in the Local Group, approaching the Milky Way",
        properties={"approach_velocity_kms": 110, "zodiac_tradition": "27° Aries"},
    ),
    _body(
        "triangulum",
        "Triangulum Galaxy (M33)",
        CosmicBodyType.GALAXY,
        CosmicScale.LOCAL_GROUP,
        1.564,
        30.660,
        distance_ly=2_730_000.0,
        magnitude=5.72,
        frequency_hz=0.08,
        description="Third-largest galaxy in the Local Group",
        properties={"zodiac_tradition": "3° Taurus"},
    ),
    _body(
        "large_magellanic_cloud",
        "Large Magellanic Cloud (LMC)",
        CosmicBodyType.GALAXY,
        CosmicScale.LOCAL_GROUP,
        5.392,
        -69.756,
        distance_ly=163_000.0,
        magnitude=0.4,
        frequency_hz=0.5,
        description="Satellite galaxy of the Milky Way, visible from the south",
    ),
    _body(
        "small_magellanic_cloud",
        "Small Magellanic Cloud (SMC)",
        CosmicBodyType.GALAXY,
        CosmicScale.LOCAL_GROUP,
        0.877,
        -72.800,
        distance_ly=200_000.0,
        magnitude=2.2,
        frequency_hz=0.4,
        description="Dwarf satellite galaxy of the Milky Way",
    ),
    _body(
        "sagittarius_dwarf",
        "Sagittarius Dwarf Elliptical Galaxy",
        CosmicBodyType.GALAXY,
        CosmicScale.LOCAL_GROUP,
        18.9219,
        -30.5453,
        distance_ly=70_000.0,
        frequency_hz=1.0,
        description="Nearest satellite galaxy, currently merging with the Milky Way",
        properties={"status": "merging"},
    ),
)


# --- Star clusters and nebulae ---------------------------------------------

_STAR_CLUSTERS: tuple[CatalogueBody, ...] = (
    _body(
        "pleiades",
        "Pleiades (Seven Sisters, M45)",
        CosmicBodyType.STAR_CLUSTER,
        CosmicScale.CLUSTER,
        3.7734,
        24.114,
        distance_ly=443.0,
        magnitude=1.6,
        frequency_hz=31.32,
        description="Famous open cluster in Taurus, significant across cultures",
        properties={"age_my": 100, "zodiac_tradition": "29° Taurus"},
    ),
    _body(
        "hyades",
        "Hyades Cluster",
        CosmicBodyType.STAR_CLUSTER,
        CosmicScale.CLUSTER,
        4.4965,
        16.948,
        distance_ly=155.0,
        magnitude=0.5,
        frequency_hz=25.0,
        description="Nearest open cluster to the Sun, the V-shaped face of Taurus",
        properties={"age_my": 625, "zodiac_tradition": "8° Gemini"},
    ),
    _body(
        "beehive",
        "Beehive Cluster (Praesepe, M44)",
        CosmicBodyType.STAR_CLUSTER,
        CosmicScale.CLUSTER,
        8.6703,
        19.621,
        distance_ly=607.0,
        magnitude=3.7,
        frequency_hz=10.0,
        description="Open cluster in Cancer, an ancient naked-eye object",
        properties={"age_my": 600, "zodiac_tradition": "7° Leo"},
    ),
    _body(
        "coma_berenices",
        "Coma Star Cluster (Melotte 111)",
        CosmicBodyType.STAR_CLUSTER,
        CosmicScale.CLUSTER,
        12.4009,
        25.652,
        distance_ly=280.0,
        magnitude=1.8,
        frequency_hz=12.0,
        description="Nearby open cluster close to the galactic north pole",
        properties={"age_my": 450, "zodiac_tradition": "24° Virgo"},
    ),
    _body(
        "orion_nebula",
        "Orion Nebula (M42)",
        CosmicBodyType.NEBULA,
        CosmicScale.CLUSTER,
        5.588,
        -5.391,
        distance_ly=1_344.0,
        magnitude=4.0,
        frequency_hz=40.0,
        description="Stellar nursery, the brightest nebula visible to the naked eye",
        properties={"zodiac_tradition": "22° Gemini"},
    ),
)


# --- Principal Pleiades -----------------------------------------------------

_PLEIADES_STARS: tuple[CatalogueBody, ...] = (
    _body(
        "alcyone",
        "Alcyone (Eta Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.791,
        24.105,
        distance_ly=443.0,
        magnitude=2.87,
        frequency_hz=33.0,
        description="Brightest star of the Pleiades, a binary system",
        properties={"nature": ["Moon", "Mars"]},
    ),
    _body(
        "atlas",
        "Atlas (27 Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.819,
        24.053,
        distance_ly=443.0,
        magnitude=3.63,
        frequency_hz=32.0,
        description="Father of the Pleiades in mythology",
    ),
    _body(
        "electra",
        "Electra (17 Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.7479,
        24.113,
        distance_ly=443.0,
        magnitude=3.70,
        frequency_hz=31.0,
        description="Third-brightest Pleiad",
    ),
    _body(
        "maia",
        "Maia (20 Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.763,
        24.368,
        distance_ly=443.0,
        magnitude=3.87,
        frequency_hz=30.0,
        description="Fourth-brightest Pleiad, mother of Hermes",
    ),
    _body(
        "merope",
        "Merope (23 Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.772,
        23.948,
        distance_ly=443.0,
        magnitude=4.18,
        frequency_hz=29.0,
        description="The 'lost Pleiad', dimmest of the seven",
    ),
    _body(
        "taygeta",
        "Taygeta (19 Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.753,
        24.467,
        distance_ly=443.0,
        magnitude=4.30,
        frequency_hz=28.0,
        description="Triple-star system in the Pleiades",
    ),
    _body(
        "celaeno",
        "Celaeno (16 Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.7467,
        24.289,
        distance_ly=443.0,
        magnitude=5.46,
        frequency_hz=27.0,
        description="Faintest of the named Pleiades",
    ),
)


# --- Supercluster reference points ------------------------------------------

_SUPERCLUSTERS: tuple[CatalogueBody, ...] = (
    _body(
        "virgo_cluster_center",
        "Virgo Cluster Centre",
        CosmicBodyType.GALACTIC_FEATURE,
        CosmicScale.SUPERCLUSTER,
        12.5133,
        12.3852,
        distance_ly=54_000_000.0,
        frequency_hz=0.01,
        description="Centre of the Virgo Cluster, heart of the Local Supercluster",
        properties={"dominant_galaxy": "M87", "zodiac_tradition": "2° Libra"},
    ),
    _body(
        "great_attractor",
        "Great Attractor",
        CosmicBodyType.GALACTIC_FEATURE,
        CosmicScale.SUPERCLUSTER,
        16.2396,
        -60.8686,
        distance_ly=250_000_000.0,
        frequency_hz=0.001,
        description=(
            "Norma Cluster (ACO 3627), the massive cluster at the core of the Great Attractor, "
            "behind the Milky Way"
        ),
        properties={"velocity_towards_kms": 600, "zodiac_tradition": "13° Sagittarius"},
    ),
    _body(
        "shapley_supercluster",
        "Shapley Supercluster",
        CosmicBodyType.SUPERCLUSTER,
        CosmicScale.SUPERCLUSTER,
        13.4676,
        -31.5265,
        distance_ly=650_000_000.0,
        frequency_hz=0.0001,
        description=(
            "Largest concentration of galaxies in the nearby universe, at its core cluster ACO 3558"
        ),
        properties={"zodiac_tradition": "2° Scorpio"},
    ),
    _body(
        "laniakea_center",
        "Laniakea Supercluster Barycentre",
        CosmicBodyType.GALACTIC_FEATURE,
        CosmicScale.COSMIC,
        10.333,
        -46.000,
        distance_ly=250_000_000.0,
        frequency_hz=0.0001,
        description="Centre of our home supercluster, identified in 2014",
        properties={"name_meaning": "Immense heaven (Hawaiian)"},
    ),
)


# --- Pulsar bodies (positioned) ---------------------------------------------

_PULSAR_BODIES: tuple[CatalogueBody, ...] = (
    _body(
        "crab_pulsar",
        "Crab Pulsar (PSR B0531+21)",
        CosmicBodyType.PULSAR,
        CosmicScale.STELLAR,
        5.575,
        22.015,
        distance_ly=6_500.0,
        frequency_hz=29.947,
        description="Young pulsar in the Crab Nebula, remnant of SN 1054",
        properties={"period_ms": 33.392, "zodiac_tradition": "24° Gemini"},
    ),
    _body(
        "vela_pulsar",
        "Vela Pulsar (PSR B0833-45)",
        CosmicBodyType.PULSAR,
        CosmicScale.STELLAR,
        8.5891,
        -45.176,
        distance_ly=936.0,
        frequency_hz=11.195,
        description="Bright gamma-ray pulsar in the Vela supernova remnant",
        properties={"period_ms": 89.328, "zodiac_tradition": "3° Virgo"},
    ),
)


# --- Extended fixed stars (Royal Watchers first) ----------------------------

_FIXED_STARS: tuple[CatalogueBody, ...] = (
    _body(
        "aldebaran",
        "Aldebaran (Alpha Tauri)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        4.598,
        16.509,
        distance_ly=65.0,
        magnitude=0.86,
        frequency_hz=40.0,
        description="Eye of the Bull, Royal Watcher of the East",
        properties={"royal_star": True, "watcher": "East", "nature": ["Mars"]},
    ),
    _body(
        "regulus",
        "Regulus (Alpha Leonis)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        10.139,
        11.967,
        distance_ly=79.0,
        magnitude=1.40,
        frequency_hz=10.0,
        description="Heart of the Lion, Royal Watcher of the North",
        properties={"royal_star": True, "watcher": "North", "nature": ["Mars", "Jupiter"]},
    ),
    _body(
        "antares",
        "Antares (Alpha Scorpii)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        16.490,
        -26.432,
        distance_ly=550.0,
        magnitude=0.91,
        frequency_hz=4.0,
        description="Heart of the Scorpion, Royal Watcher of the West",
        properties={"royal_star": True, "watcher": "West", "nature": ["Mars", "Jupiter"]},
    ),
    _body(
        "fomalhaut",
        "Fomalhaut (Alpha Piscis Austrini)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        22.960,
        -29.622,
        distance_ly=25.0,
        magnitude=1.16,
        frequency_hz=7.83,
        description="Mouth of the Fish, Royal Watcher of the South",
        properties={"royal_star": True, "watcher": "South", "nature": ["Venus", "Mercury"]},
    ),
    _body(
        "sirius",
        "Sirius (Alpha Canis Majoris)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        6.752,
        -16.716,
        distance_ly=8.6,
        magnitude=-1.46,
        frequency_hz=50.0,
        description="The Dog Star, brightest star in the night sky",
        properties={"nature": ["Jupiter", "Mars"], "binary": True},
    ),
    _body(
        "canopus",
        "Canopus (Alpha Carinae)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        6.400,
        -52.696,
        distance_ly=310.0,
        magnitude=-0.74,
        frequency_hz=2.0,
        description="Second-brightest star, a southern navigation star",
        properties={"nature": ["Saturn", "Jupiter"]},
    ),
    _body(
        "arcturus",
        "Arcturus (Alpha Bootis)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        14.261,
        19.182,
        distance_ly=37.0,
        magnitude=-0.05,
        frequency_hz=18.0,
        description="The Bear Guard, fourth-brightest star",
        properties={"nature": ["Mars", "Jupiter"]},
    ),
    _body(
        "vega",
        "Vega (Alpha Lyrae)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        18.616,
        38.784,
        distance_ly=25.0,
        magnitude=0.03,
        frequency_hz=12.0,
        description="The Harp Star, a former and future pole star",
        properties={"nature": ["Venus", "Mercury"]},
    ),
    _body(
        "capella",
        "Capella (Alpha Aurigae)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        5.278,
        45.998,
        distance_ly=43.0,
        magnitude=0.08,
        frequency_hz=25.0,
        description="The Little She-Goat, sixth-brightest star",
        properties={"nature": ["Mars", "Mercury"]},
    ),
    _body(
        "rigel",
        "Rigel (Beta Orionis)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        5.242,
        -8.202,
        distance_ly=860.0,
        magnitude=0.13,
        frequency_hz=35.0,
        description="Foot of Orion, a blue supergiant",
        properties={"nature": ["Jupiter", "Mars"]},
    ),
    _body(
        "procyon",
        "Procyon (Alpha Canis Minoris)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        7.655,
        5.225,
        distance_ly=11.0,
        magnitude=0.37,
        frequency_hz=22.0,
        description="'Before the Dog', rising ahead of Sirius",
        properties={"nature": ["Mercury", "Mars"]},
    ),
    _body(
        "betelgeuse",
        "Betelgeuse (Alpha Orionis)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        5.919,
        7.407,
        distance_ly=700.0,
        magnitude=0.42,
        frequency_hz=6.0,
        description="Shoulder of Orion, a red supergiant",
        properties={"nature": ["Mars", "Mercury"]},
    ),
    _body(
        "altair",
        "Altair (Alpha Aquilae)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        19.846,
        8.868,
        distance_ly=17.0,
        magnitude=0.76,
        frequency_hz=14.0,
        description="The Flying Eagle, a Summer Triangle star",
        properties={"nature": ["Mars", "Jupiter"]},
    ),
    _body(
        "deneb",
        "Deneb (Alpha Cygni)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        20.690,
        45.280,
        distance_ly=2_600.0,
        magnitude=1.25,
        frequency_hz=8.0,
        description="Tail of the Swan, a Summer Triangle star",
        properties={"nature": ["Venus", "Mercury"]},
    ),
    _body(
        "polaris",
        "Polaris (Alpha Ursae Minoris)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        2.530,
        89.264,
        distance_ly=433.0,
        magnitude=2.02,
        frequency_hz=7.83,
        description="The North Star, the celestial anchor",
        properties={"nature": ["Saturn", "Venus"]},
    ),
    _body(
        "spica",
        "Spica (Alpha Virginis)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        13.420,
        -11.161,
        distance_ly=250.0,
        magnitude=0.97,
        frequency_hz=10.5,
        description="The Ear of Wheat, a fortunate star",
        properties={"nature": ["Venus", "Mars"]},
    ),
    _body(
        "algol",
        "Algol (Beta Persei)",
        CosmicBodyType.STAR,
        CosmicScale.STELLAR,
        3.136,
        40.956,
        distance_ly=90.0,
        magnitude=2.12,
        frequency_hz=3.0,
        description="The Demon Star, an eclipsing binary",
        properties={"nature": ["Saturn", "Jupiter"], "eclipse_period_days": 2.867},
    ),
)


_ROYAL_STAR_KEYS: tuple[str, ...] = ("aldebaran", "regulus", "antares", "fomalhaut")

_ALL_GROUPS: tuple[tuple[CatalogueBody, ...], ...] = (
    _GALACTIC_FEATURES,
    _LOCAL_GROUP,
    _STAR_CLUSTERS,
    _PLEIADES_STARS,
    _SUPERCLUSTERS,
    _PULSAR_BODIES,
    _FIXED_STARS,
)

ALL_BODIES: dict[str, CatalogueBody] = {body.key: body for group in _ALL_GROUPS for body in group}

PULSAR_TIMINGS: dict[str, PulsarTiming] = {
    "crab_pulsar": PulsarTiming(
        "crab_pulsar", "Crab Pulsar (PSR B0531+21)", 33.392, 29.947, 4.21e-13, 1_260.0
    ),
    "vela_pulsar": PulsarTiming(
        "vela_pulsar", "Vela Pulsar (PSR B0833-45)", 89.328, 11.195, 1.25e-13, 11_000.0
    ),
    "first_pulsar": PulsarTiming(
        "first_pulsar", "PSR B1919+21 (first discovered)", 1337.302, 0.748, 1.35e-15, 16_000_000.0
    ),
    "millisecond_pulsar": PulsarTiming(
        "millisecond_pulsar",
        "PSR J1748-2446ad (fastest known)",
        1.396,
        716.356,
        None,
        None,
    ),
    "double_pulsar": PulsarTiming(
        "double_pulsar", "PSR J0737-3039A (double pulsar)", 22.699, 44.054, 1.76e-18, 210_000_000.0
    ),
}

# Earth's slow drift through the galaxy — a fixed reference frame, not a
# per-instant ephemeris (the Sun's galactic coordinates change negligibly on
# human timescales).
_GALACTIC_POSITION: dict[str, Any] = {
    "distance_from_center_ly": 26_000,
    "galactic_longitude": 0.0,
    "galactic_latitude": 0.0,
    "spiral_arm": "Orion-Cygnus Arm (Orion Spur)",
    "local_environment": "Local Bubble",
    "velocity_around_center_kms": 220,
    "orbital_period_my": 225,
    "position_in_supercluster": "Virgo Supercluster / Laniakea",
    "movement_toward": "Great Attractor",
}

_BRAINWAVE_MIN_HZ = 0.5
_BRAINWAVE_MAX_HZ = 100.0


class CosmicCatalogue:
    """Query surface over the extended cosmic-body catalogue.

    The catalogue answers by-type and by-scale queries, bins bodies into
    zodiac signs from their computed ecliptic longitudes, derives the pulsar
    cosmic-metronome frequencies, and reports catalogue statistics and the
    Sun's galactic position. Construction copies the module tables so a caller
    cannot mutate the shared catalogue.
    """

    def __init__(self) -> None:
        """Copy the shared bodies and pulsar timings so the instance cannot mutate them."""
        self._bodies: dict[str, CatalogueBody] = dict(ALL_BODIES)
        self._pulsars: dict[str, PulsarTiming] = dict(PULSAR_TIMINGS)

    def get_all_bodies(self) -> dict[str, CatalogueBody]:
        """Return a copy of the full ``key → body`` mapping."""
        return dict(self._bodies)

    def get_body(self, key: str) -> CatalogueBody | None:
        """Look up a body by key, case-insensitively; ``None`` if absent."""
        body = self._bodies.get(key)
        if body is not None:
            return body
        lower = key.lower()
        for candidate in self._bodies.values():
            if candidate.key == lower or candidate.name.lower() == lower:
                return candidate
        return None

    def get_bodies_by_type(self, body_type: CosmicBodyType) -> list[CatalogueBody]:
        """Return every body of the given :class:`CosmicBodyType`."""
        return [b for b in self._bodies.values() if b.body_type == body_type]

    def get_bodies_by_scale(self, scale: CosmicScale) -> list[CatalogueBody]:
        """Return every body at the given :class:`CosmicScale`."""
        return [b for b in self._bodies.values() if b.scale == scale]

    def get_royal_stars(self) -> list[CatalogueBody]:
        """Return the four Royal Watcher stars in cardinal order."""
        return [self._bodies[key] for key in _ROYAL_STAR_KEYS]

    def get_pulsar_timings(self) -> dict[str, PulsarTiming]:
        """Return a copy of the pulsar timing table."""
        return dict(self._pulsars)

    def get_cosmic_metronome_frequencies(self) -> list[float]:
        """Pulsar rotation fundamentals and harmonics inside the brainwave band.

        For each pulsar the rotation fundamental and its first twelve harmonics
        (``k · f``) are taken, and those landing within 0.5–100 Hz are kept. The
        result is sorted and de-duplicated, giving a set of physical timing
        references for exploration or experimental audio design. This
        transformation does not establish a biological effect.
        """
        frequencies: set[float] = set()
        for pulsar in self._pulsars.values():
            for harmonic in pulsar.harmonics():
                if _BRAINWAVE_MIN_HZ <= harmonic <= _BRAINWAVE_MAX_HZ:
                    frequencies.add(round(harmonic, 3))
        return sorted(frequencies)

    def get_frequency_mappings(self) -> dict[str, float]:
        """Return ``key → frequency_hz`` for every body that carries one."""
        return {
            key: body.frequency_hz
            for key, body in self._bodies.items()
            if body.frequency_hz is not None
        }

    def get_zodiac_positions(self) -> dict[str, list[dict[str, Any]]]:
        """Group bodies by zodiac sign, sorted by degree within each sign.

        The sign and the degree come from each body's *computed* ecliptic
        longitude, so the binning reflects the J2000 equatorial coordinates and
        the obliquity transform rather than a tabulated constant.
        """
        by_sign: dict[str, list[dict[str, Any]]] = {sign: [] for sign in _ZODIAC_SIGNS}
        for body in self._bodies.values():
            ecl = body.ecliptic
            by_sign[ecl.zodiac_sign].append(
                {
                    "key": body.key,
                    "name": body.name,
                    "type": body.body_type.value,
                    "degree": round(ecl.degree_in_sign, 4),
                    "magnitude": body.magnitude,
                }
            )
        for entries in by_sign.values():
            entries.sort(key=lambda item: item["degree"])
        return by_sign

    def get_statistics(self) -> dict[str, Any]:
        """Return catalogue counts by type and by scale plus headline totals."""
        by_type: dict[str, int] = {}
        by_scale: dict[str, int] = {}
        for body in self._bodies.values():
            by_type[body.body_type.value] = by_type.get(body.body_type.value, 0) + 1
            by_scale[body.scale.value] = by_scale.get(body.scale.value, 0) + 1
        return {
            "total_bodies": len(self._bodies),
            "by_type": by_type,
            "by_scale": by_scale,
            "pulsars": len(self._pulsars),
            "frequency_mappings": len(self.get_frequency_mappings()),
            "royal_stars": len(_ROYAL_STAR_KEYS),
        }

    def galactic_position(self) -> dict[str, Any]:
        """Return the Sun's approximate position within the galaxy."""
        return dict(_GALACTIC_POSITION)


_catalogue: CosmicCatalogue | None = None


@made_once
def get_catalogue() -> CosmicCatalogue:
    """Return the process-wide :class:`CosmicCatalogue` singleton."""
    global _catalogue
    if _catalogue is None:
        _catalogue = CosmicCatalogue()
    return _catalogue
