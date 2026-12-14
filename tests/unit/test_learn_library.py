# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Learn Library
"""Learn library: integrity, agreement with the chart scheme and the Moon view, the geometry
claims recomputed, search, gaps, and the traditional and statistical readings."""

from __future__ import annotations

import math
from itertools import product

import numpy as np
import pytest

from fluctara.cosmic.astrology import (
    ASPECT_DEFS,
    EXALTATIONS,
    SIGN_LIST,
    Planet,
    ZodiacSign,
    dignity,
)
from fluctara.cosmic.sky import lunar_phase
from fluctara.learn import catalogue, geometry, lunar, readings, zodiac
from fluctara.learn.brain_waves import BRAIN_WAVE_ENTRIES
from fluctara.learn.entries import Entry, Evidence, Fact, Section, Source, Topic
from fluctara.learn.planets import PLANET_ENTRIES
from fluctara.learn.sections import ASTROLOGY_TESTS, esoteric, tradition
from fluctara.learn.signs import SIGN_ENTRIES
from fluctara.learn.sky_facts import INGRESS_WINDOWS
from fluctara.learn.sources import CCW_COMPILATION
from fluctara.learn.statistics import Direction, Strength, read_correlation, strength_of
from fluctara.personalization.research_params import BAND_RANGES

_ASTROLOGY_TOPICS = {Topic.PLANET, Topic.SIGN, Topic.HOUSE, Topic.ASPECT, Topic.LUNAR_PHASE}


def _facts(entry: Entry) -> dict[str, Fact]:
    """Index an entry's facts by their display label."""
    return {fact.label: fact for fact in entry.facts}


def _entry(topic: Topic, key: str) -> Entry:
    """Return a required catalogue entry and fail the test if absent."""
    found = catalogue.entry(topic, key)
    assert found is not None, (topic, key)
    return found


# ---------------------------------------------------------------- integrity


def test_ids_are_unique_and_every_link_resolves() -> None:
    """All 66 catalogue entry identifiers are unique and every related/path reference resolves."""
    ids = [item.id for item in catalogue.ENTRIES]
    assert len(ids) == len(set(ids)) == 66
    for item in catalogue.ENTRIES:
        for related in item.related:
            assert catalogue.entry_by_id(related) is not None, (item.id, related)
    for path in catalogue.LEARNING_PATHS:
        for step in path.steps:
            assert step.key is None or catalogue.entry(step.topic, step.key) is not None


def test_every_entry_is_labelled_and_sourced() -> None:
    """Every entry carries summary, keywords, sections, evidence labels and valid citations."""
    for item in catalogue.ENTRIES:
        assert item.summary and item.keywords and item.sections, item.id
        assert item.evidence, item.id
        for source in item.sources:
            assert source.citation
            assert source.url == "" or source.url.startswith("https://")
        blocks = item.text_blocks()
        assert item.name in blocks and item.summary in blocks


def test_astrology_is_never_presented_as_science() -> None:
    """Astrology topics carry cultural-tradition labels and controlled-test sections."""
    for item in catalogue.ENTRIES:
        if item.topic in _ASTROLOGY_TOPICS:
            assert item.summary_evidence is Evidence.CULTURAL_TRADITION, item.id
            assert ASTROLOGY_TESTS in item.sections, item.id
        if item.topic is Topic.SACRED_GEOMETRY:
            assert Evidence.ESOTERIC_TRADITION in item.evidence, item.id
            assert any("biometric" in note for note in item.corrections), item.id


def test_entry_evidence_and_sources_are_ordered_and_deduplicated() -> None:
    """Entry evidence classes and sources preserve canonical order without duplicates."""
    first = Source("a", "A")
    second = Source("b", "B")
    item = Entry(
        topic=Topic.RHYTHM,
        key="k",
        name="N",
        symbol="",
        summary="S",
        summary_evidence=Evidence.CULTURAL_TRADITION,
        keywords=("K",),
        sections=(Section("H", Evidence.MATHEMATICS, "T", ("I",), (first, second)),),
        facts=(Fact("L", "V", Evidence.ASTRONOMY, (second, first)),),
    )
    assert item.id == "rhythm:k"
    assert item.evidence == (Evidence.ASTRONOMY, Evidence.MATHEMATICS, Evidence.CULTURAL_TRADITION)
    assert item.sources == (first, second)
    assert item.text_blocks() == ("N", "S", "K", "H", "T", "I", "L V")


def test_section_constructors_label_their_evidence() -> None:
    """Tradition and esoteric section helpers attach the expected evidence class and source."""
    assert tradition("H").evidence is Evidence.CULTURAL_TRADITION
    assert tradition("H").sources == (CCW_COMPILATION,)
    assert esoteric("H", "T", ("I",), ()).evidence is Evidence.ESOTERIC_TRADITION


# ---------------------------------------------------------------- zodiac scheme


def test_zodiac_scheme() -> None:
    """Elements, modalities, opposites, domiciles, rulerships and exaltations match the scheme."""
    assert [zodiac.element(sign).value for sign in SIGN_LIST[:4]] == [
        "fire",
        "earth",
        "air",
        "water",
    ]
    assert zodiac.modality(ZodiacSign.PISCES) is zodiac.Modality.MUTABLE
    assert zodiac.opposite(ZodiacSign.ARIES) is ZodiacSign.LIBRA
    assert zodiac.domiciles(Planet.MERCURY) == (ZodiacSign.GEMINI, ZodiacSign.VIRGO)
    assert zodiac.domiciles(Planet.PLUTO, traditional=True) == ()
    assert zodiac.rulership_text(Planet.SUN) == "Leo"
    assert (
        zodiac.rulership_text(Planet.SATURN)
        == "Capricorn (modern); traditionally Capricorn and Aquarius"
    )
    assert (
        zodiac.rulership_text(Planet.NEPTUNE)
        == "Pisces (modern; no sign in the traditional scheme)"
    )
    assert zodiac.exaltation_text(Planet.SUN) == "Aries 19°"
    assert zodiac.exaltation_text(Planet.URANUS) is None
    assert zodiac.PLANET_NAMES[Planet.NORTH_NODE] == "North Node"


def test_planet_dignities_agree_with_the_charts() -> None:
    """Planet detriment, exaltation and fall facts agree with the astrology dignity table."""
    for item in PLANET_ENTRIES:
        planet = Planet(item.key)
        facts = _facts(item)
        detriment_names = facts["Detriment"].value.split(" and ")
        for name in detriment_names:
            assert dignity(planet, ZodiacSign(name.lower())) == "detriment"
        if planet in EXALTATIONS:
            # The chart names the stronger dignity first: Mercury is both at home and exalted
            # in Virgo, and both in detriment and in fall in Pisces.
            assert dignity(planet, EXALTATIONS[planet][0]) in {"exaltation", "domicile"}
            assert dignity(planet, ZodiacSign(facts["Fall"].value.lower())) in {"fall", "detriment"}
        else:
            assert "Exaltation" not in facts and "Fall" not in facts
    mars = _entry(Topic.PLANET, "mars")
    assert _facts(mars)["Rules"].value == "Aries (modern); traditionally Aries and Scorpio"
    assert len(mars.corrections) == 2
    assert len(_entry(Topic.PLANET, "venus").corrections) == 1


def test_sign_facts_use_the_computed_windows() -> None:
    """Sign entries cite the computed UTC ingress windows and zodiac elements."""
    for item in SIGN_ENTRIES:
        sign = ZodiacSign(item.key)
        facts = _facts(item)
        (early_month, early_day), (late_month, late_day) = INGRESS_WINDOWS[sign]
        assert f"between {early_day} " in facts["Sun enters (UTC)"].value
        assert f"and {late_day} " in facts["Sun enters (UTC)"].value
        assert facts["Element"].value == zodiac.element(sign).value
    scorpio = _facts(_entry(Topic.SIGN, "scorpio"))
    assert scorpio["Ruler"].value == "Pluto (modern); traditionally Mars"
    assert scorpio["Ecliptic longitude"].value == "210°–240° from the equinox of date"
    assert _entry(Topic.SIGN, "leo").related == ("planet:sun", "sign:virgo")


def test_lunar_phase_facts_match_the_moon_view() -> None:
    """Lunar phase elongation sectors and illuminated disc fractions match the Moon view."""
    for index, item in enumerate(lunar.LUNAR_PHASE_ENTRIES):
        centre = index * lunar.PHASE_WIDTH_DEG
        for elongation in (centre - 22.0, centre, centre + 22.0):
            assert lunar_phase(0.0, elongation % 360.0).phase_name == item.key
        low, high = (
            float(part.rstrip("%")) for part in _facts(item)["Disc illuminated"].value.split("–")
        )
        assert low <= lunar.illuminated_fraction(centre) * 100 <= high
    assert (
        _facts(lunar.LUNAR_PHASE_ENTRIES[0])["Elongation in the Moon view"].value == "337.5°–22.5°"
    )
    assert _facts(lunar.LUNAR_PHASE_ENTRIES[0])["Disc illuminated"].value == "0.0%–3.8%"
    assert _facts(lunar.LUNAR_PHASE_ENTRIES[4])["Disc illuminated"].value == "96.2%–100.0%"
    assert _facts(lunar.LUNAR_PHASE_ENTRIES[7])["Elongation in Rudhyar's cycle"].value == "315°–0°"


def test_aspect_entries_use_chart_angles() -> None:
    """Aspect entries display the exact angles and orbs from ASPECT_DEFS."""
    for item in catalogue.search(topic=Topic.ASPECT):
        angle, orb = ASPECT_DEFS[item.key]
        assert _facts(item)["Angle"].value == f"{angle:g}°"
        assert _facts(item)["Orb in charts"].value == f"±{orb:g}°"


def test_house_names_mark_angles() -> None:
    """House entries name the angular houses and link their related houses."""
    houses = {item.key: item for item in catalogue.search(topic=Topic.HOUSE)}
    assert houses["10"].name == "Tenth House (Midheaven)"
    assert houses["10"].corrections and not houses["2"].corrections
    assert houses["12"].related == ("house:1",)


def test_brain_wave_ranges_are_the_preset_ranges() -> None:
    """Brain-wave band symbols match FLUCTARA's preset frequency ranges."""
    for item in BRAIN_WAVE_ENTRIES:
        low, high = BAND_RANGES[item.key]
        assert item.symbol == f"{low:g}–{high:g} Hz"
    assert any("30–100 Hz" in note for note in _entry(Topic.BRAIN_WAVE, "gamma").corrections)
    assert _entry(Topic.BRAIN_WAVE, "beta").corrections == ()


# ---------------------------------------------------------------- geometry claims


def _projection(vertices: np.ndarray, axis: tuple[float, float, float]) -> np.ndarray:
    """Orthogonally project 3D vertices onto a plane perpendicular to ``axis``."""
    normal = np.array(axis, dtype=float) / np.linalg.norm(axis)
    helper = np.array([1.0, 0.0, 0.0]) if abs(normal[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(normal, helper)
    u /= np.linalg.norm(u)
    v = np.cross(normal, u)
    return np.stack([vertices @ u, vertices @ v], axis=1)


_METATRON = np.array(
    [(0.0, 0.0)]
    + [
        (ring * math.cos(math.radians(60 * k)), ring * math.sin(math.radians(60 * k)))
        for ring in (1.0, 2.0)
        for k in range(6)
    ]
)


def _fits_metatron(points: np.ndarray) -> bool:
    """Whether some scale and rotation put every point on one of Metatron's thirteen centres.

    The farthest point must land on a ring of radius 1 or 2 at a multiple of 60°, and the
    centres' six-fold symmetry lets that be 0°.
    """
    radii = np.linalg.norm(points, axis=1)
    far = int(np.argmax(radii))
    angle = math.atan2(points[far, 1], points[far, 0])
    rotation = np.array(
        [[math.cos(-angle), -math.sin(-angle)], [math.sin(-angle), math.cos(-angle)]]
    )
    for ring in (1.0, 2.0):
        placed = (points @ rotation.T) * (ring / radii[far])
        distances = np.linalg.norm(placed[:, None, :] - _METATRON[None, :, :], axis=2)
        if np.all(distances.min(axis=1) < 1e-9):
            return True
    return False


def test_platonic_solid_claim_is_recomputed() -> None:
    """Recompute which Platonic solids project onto Metatron's Cube centres."""
    phi = geometry.PHI
    cube = np.array(list(product((1.0, -1.0), repeat=3)))
    tetrahedron = np.array([v for v in cube if np.prod(v) > 0])
    octahedron = np.array([s * row for row in np.eye(3) for s in (1.0, -1.0)])
    icosahedron = np.array(
        [v for a in (1.0, -1.0) for b in (phi, -phi) for v in ((0, a, b), (a, b, 0), (b, 0, a))]
    )
    dodecahedron = np.array(
        [*cube]
        + [
            v
            for a in (1.0, -1.0)
            for b in (phi, -phi)
            for v in ((0, a / phi, b), (a / phi, b, 0), (b, 0, a / phi))
        ]
    )
    three_fold = (1.0, 1.0, 1.0)
    assert _fits_metatron(_projection(cube, three_fold))
    assert _fits_metatron(_projection(tetrahedron, three_fold))
    assert _fits_metatron(_projection(octahedron, three_fold))
    for solid in (icosahedron, dodecahedron):
        for axis in (
            three_fold,
            (0.0, 1.0, phi),
            (0.0, 0.0, 1.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0 / phi, phi),
        ):
            assert not _fits_metatron(_projection(solid, axis))
    ico_radii = np.linalg.norm(_projection(icosahedron, three_fold), axis=1)
    dodeca_radii = np.linalg.norm(_projection(dodecahedron, three_fold), axis=1)
    assert ico_radii.min() / ico_radii.max() == pytest.approx(1.0 / phi)
    assert sorted(set(np.round(dodeca_radii / dodeca_radii.max(), 9)))[1] == pytest.approx(
        1 / math.sqrt(2)
    )


def test_vesica_figures() -> None:
    """Vesica Piscis height ratio, lens area and golden ratio satisfy exact identities."""
    radius = 1.0
    half_height = math.sqrt(radius**2 - (radius / 2) ** 2)
    assert 2 * half_height / radius == pytest.approx(geometry.VESICA_HEIGHT_TO_WIDTH)
    lens = 2 * radius**2 * math.acos(0.5) - 0.5 * math.sqrt(4 * radius**2 - 1)
    assert lens == pytest.approx(geometry.VESICA_AREA_PER_RADIUS_SQUARED)
    assert pytest.approx(geometry.PHI + 1) == geometry.PHI**2


# ---------------------------------------------------------------- catalogue


def test_lookup_normalises_keys() -> None:
    """Catalogue lookups normalise whitespace, hyphens and case."""
    assert catalogue.entry(Topic.LUNAR_PHASE, " Full-Moon ") is lunar.LUNAR_PHASE_ENTRIES[4]
    assert catalogue.entry(Topic.SACRED_GEOMETRY, "Flower of Life") is geometry.FLOWER_OF_LIFE
    assert catalogue.entry(Topic.PLANET, "chiron") is None
    assert catalogue.normalise_key("A b-c") == "a_b_c"


def test_search() -> None:
    """Catalogue search handles empty queries, topic filters, multi-term matches and misses."""
    assert catalogue.search() == catalogue.ENTRIES
    assert catalogue.search("   ") == catalogue.ENTRIES
    assert {item.topic for item in catalogue.search(topic=Topic.RHYTHM)} == {Topic.RHYTHM}
    golden = catalogue.search("golden")
    assert golden[0] is geometry.GOLDEN_RATIO and geometry.FIBONACCI_SPIRAL in golden
    assert catalogue.search("SATURN return") == (_entry(Topic.PLANET, "saturn"),)
    assert catalogue.search("schumann", Topic.BRAIN_WAVE) == ()
    assert catalogue.search("zzzz not there") == ()


def test_topic_counts_and_gaps() -> None:
    """Topic counts sum to the full catalogue and known gaps and evidence descriptions match."""
    counts = catalogue.topic_counts()
    assert list(counts) == list(Topic)
    assert sum(counts.values()) == len(catalogue.ENTRIES)
    assert [(gap.topic, gap.key, gap.name) for gap in catalogue.gaps()] == [
        (Topic.PLANET, "north_node", "North Node"),
        (Topic.PLANET, "chiron", "Chiron"),
        (Topic.ASPECT, "semisextile", "Semi-sextile"),
    ]
    assert set(catalogue.EVIDENCE_DESCRIPTIONS) == set(Evidence)


# ---------------------------------------------------------------- readings


def test_placement_reading_with_blend_dignity_and_house() -> None:
    """A placement with a house blends planet, sign, dignity, house prose and disclaimer."""
    reading = readings.read_placement(Planet.MARS, ZodiacSign.ARIES, 1)
    assert reading.title == "Mars in Aries, house 1"
    assert reading.paragraphs[0] == (
        "Mars represents action, energy and desire. In Aries, a fire cardinal sign, tradition "
        "colours these themes with initiative and courage."
    )
    assert (
        reading.paragraphs[1]
        == "The placement is read as someone who acts with direct, courageous, pioneering energy."
    )
    assert reading.paragraphs[2] == "Tradition counts Mars in Aries as in its domicile."
    assert reading.paragraphs[3].startswith("In the First House (Ascendant), these themes")
    assert reading.paragraphs[-1] == readings.READING_NOTE
    assert reading.related == ("planet:mars", "sign:aries", "house:1")


def test_placement_reading_peregrine_without_house() -> None:
    """A peregrine placement without a house omits house prose and uses vowel articles."""
    reading = readings.read_placement(Planet.VENUS, ZodiacSign.GEMINI)
    assert reading.title == "Venus in Gemini"
    assert "an air mutable sign" in reading.paragraphs[0]
    assert reading.paragraphs[1].endswith("neither strengthened nor weakened by the sign.")
    assert len(reading.paragraphs) == 3
    assert "an earth" in readings.read_placement(Planet.SUN, ZodiacSign.TAURUS).paragraphs[0]


def test_placement_reading_rejects_bad_input() -> None:
    """Placement readings reject unsupported bodies and out-of-range houses."""
    with pytest.raises(KeyError):
        readings.read_placement(Planet.CHIRON, ZodiacSign.LEO)
    with pytest.raises(ValueError, match="house"):
        readings.read_placement(Planet.SUN, ZodiacSign.LEO, 13)


def test_aspect_reading_matches_pairs_in_either_order() -> None:
    """Aspect readings are symmetric in planet order and reject duplicate or unknown inputs."""
    forward = readings.read_aspect(Planet.SUN, Planet.MOON, "opposition")
    backward = readings.read_aspect(Planet.MOON, Planet.SUN, "opposition")
    assert forward.paragraphs[1] == backward.paragraphs[1]
    assert forward.paragraphs[2] == "Charts count the opposition within ±8° of 180°."
    assert backward.related == ("planet:moon", "aspect:opposition", "planet:sun")
    plain = readings.read_aspect(Planet.SATURN, Planet.URANUS, "quincunx")
    assert plain.title == "Saturn quincunx Uranus"
    assert len(plain.paragraphs) == 3
    assert plain.paragraphs[1] == "Charts count the quincunx (inconjunct) within ±3° of 150°."
    assert set(readings.READABLE_BODIES) == {Planet(item.key) for item in PLANET_ENTRIES}
    assert set(readings.READABLE_ASPECTS) <= set(ASPECT_DEFS)
    with pytest.raises(ValueError, match="different"):
        readings.read_aspect(Planet.SUN, Planet.SUN, "conjunction")
    with pytest.raises(KeyError):
        readings.read_aspect(Planet.SUN, Planet.MOON, "semisextile")


# ---------------------------------------------------------------- correlation


@pytest.mark.parametrize(
    ("coefficient", "strength"),
    [
        (0.0, Strength.NONE),
        (0.29, Strength.WEAK),
        (-0.3, Strength.MODERATE),
        (0.7, Strength.STRONG),
        (-1.0, Strength.STRONG),
    ],
)
def test_strength_bands_are_inclusive_at_their_lower_edge(
    coefficient: float, strength: Strength
) -> None:
    """Correlation strength thresholds classify exact boundary values inclusively."""
    assert strength_of(coefficient) is strength


def test_positive_correlation_with_lead() -> None:
    """Positive correlation readings state rising co-movement and first-signal lead."""
    reading = read_correlation("breathing", "HRV", 0.45, 30, "seconds")
    assert reading.direction is Direction.POSITIVE and reading.strength is Strength.MODERATE
    assert reading.text.startswith(
        "breathing and HRV show a moderate positive correlation (r = 0.45)."
    )
    assert "HRV tends to rise too" in reading.text
    assert (
        reading.lag_text == "Changes in breathing come first; HRV follows about 30 seconds later."
    )
    assert reading.related == ("statistics:correlation", "statistics:lag")


def test_negative_correlation_is_opposite_movement() -> None:
    """Negative correlation readings describe opposite movement and second-signal lead."""
    reading = read_correlation("A", "B", -0.8, -2.5, "minutes")
    assert reading.direction is Direction.NEGATIVE
    assert "When A rises, B tends to fall" in reading.text
    assert reading.lag_text == "Changes in B come first; A follows about 2.5 minutes later."


def test_zero_correlation_has_no_direction() -> None:
    """Zero correlation reports no direction, no strength and simultaneous timing."""
    reading = read_correlation("A", "B", 0.0)
    assert reading.direction is Direction.NONE and reading.strength is Strength.NONE
    assert reading.text.startswith("A and B show no correlation (r = 0.00). A and B show no linear")
    assert reading.lag_text == "The changes coincide, with no measurable delay."
    assert reading.related == ("statistics:correlation",)


@pytest.mark.parametrize(("coefficient", "lag"), [(1.5, 0.0), (math.nan, 0.0), (0.5, math.inf)])
def test_correlation_rejects_invalid_numbers(coefficient: float, lag: float) -> None:
    """Out-of-range coefficients and non-finite correlation inputs raise ValueError."""
    with pytest.raises(ValueError):
        read_correlation("A", "B", coefficient, lag)
