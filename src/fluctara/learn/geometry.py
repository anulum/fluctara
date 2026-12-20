# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Learn Sacred Geometry
"""Entries for the sacred geometry patterns: the esoteric teaching beside the mathematics.

Each entry keeps the compilation's significance list as esoteric teaching and adds what can be
proved or documented about the figure. The compilation's "In CCW context" paragraphs, which
said the patterns appear in a user's biometric data, are left out: FLUCTARA detects no such
patterns, and every entry records the omission.
"""

from __future__ import annotations

import math

from fluctara.learn.entries import Entry, Evidence, Fact, Section, Topic
from fluctara.learn.sections import esoteric
from fluctara.learn.sources import (
    BAULE_MCFEE_1963,
    CCW_COMPILATION,
    EUCLID_ELEMENTS,
    FALBO_2005,
    FECHNER_1876,
    FIBONACCI_1202,
    KEPLER_1619,
    LEONARDO_CODEX_ATLANTICUS,
    MARKOWSKY_1992,
    MCCRATY_2015,
    MELCHIZEDEK_1999,
    MURRAY_1904,
    PACIOLI_1509,
    SCHOLEM_1941,
    SWINTON_2016,
    VITRUVIUS,
    WATSON_CRICK_1953,
)

PHI = (1.0 + math.sqrt(5.0)) / 2.0
VESICA_HEIGHT_TO_WIDTH = math.sqrt(3.0)
VESICA_AREA_PER_RADIUS_SQUARED = 2.0 * math.pi / 3.0 - math.sqrt(3.0) / 2.0

_NO_DETECTION = (
    "The compilation's “In CCW context” paragraph and practical meaning, which read the "
    "pattern into a user's biometric data, are left out: FLUCTARA detects no geometric "
    "patterns in biometrics."
)


def _pattern(
    key: str,
    name: str,
    symbol: str,
    summary: str,
    keywords: tuple[str, ...],
    sections: tuple[Section, ...],
    facts: tuple[Fact, ...] = (),
    related: tuple[str, ...] = (),
    corrections: tuple[str, ...] = (),
) -> Entry:
    """Return a sacred geometry entry whose summary states the figure mathematically."""
    return Entry(
        topic=Topic.SACRED_GEOMETRY,
        key=key,
        name=name,
        symbol=symbol,
        summary=summary,
        summary_evidence=Evidence.MATHEMATICS,
        keywords=keywords,
        sections=sections,
        facts=facts,
        related=related,
        corrections=(_NO_DETECTION, *corrections),
    )


VESICA_PISCIS = _pattern(
    "vesica_piscis",
    "Vesica Piscis",
    "Two overlapping circles",
    "Two circles of the same radius, each centred on the other's circumference. The "
    "almond-shaped region they share is the vesica piscis itself.",
    ("Intersection", "Creation", "Square root of 3"),
    (
        esoteric(
            "Significance in esoteric teaching",
            items=(
                "The intersection of two worlds or states",
                "A symbol of creation and the womb",
                "A gateway between dimensions",
                "The foundation of the Flower of Life",
                "Associated with divine feminine energy",
            ),
        ),
        Section(
            "Geometry",
            Evidence.MATHEMATICS,
            "The shared region is √3 times as tall as it is wide: its width is the radius r "
            "and its height r√3. The two centres and either crossing point form an equilateral "
            "triangle, the construction of Euclid's first proposition.",
            sources=(EUCLID_ELEMENTS,),
        ),
        Section(
            "History",
            Evidence.HISTORY,
            "The Latin name means “bladder of a fish”. The pointed oval framing figures in "
            "medieval Christian art, the mandorla, has this shape, and it resembles the "
            "early Christian fish sign.",
        ),
    ),
    facts=(
        Fact("Height to width", f"√3 ≈ {VESICA_HEIGHT_TO_WIDTH:.4f}", Evidence.MATHEMATICS),
        Fact(
            "Area of the shared region",
            f"(2π/3 − √3/2) r² ≈ {VESICA_AREA_PER_RADIUS_SQUARED:.4f} r²",
            Evidence.MATHEMATICS,
        ),
    ),
    related=("sacred_geometry:flower_of_life",),
    corrections=(
        "“Source of the 'fish' symbol in Christianity” is softened to a resemblance: the "
        "derivation is asserted, not documented.",
        "“Mathematical source of the square root of 3” moves from the significance list to "
        "the geometry.",
    ),
)

FLOWER_OF_LIFE = _pattern(
    "flower_of_life",
    "Flower of Life",
    "Overlapping circles in a hexagonal pattern",
    "Circles of one radius centred on the points of a hexagonal lattice whose spacing equals "
    "the radius, so each circle passes through the centres of its six neighbours. The usual "
    "figure shows nineteen circles inside a bounding circle.",
    ("Hexagonal lattice", "Interconnection", "Seed of Life"),
    (
        esoteric(
            "Significance in esoteric teaching",
            "The pattern is taught as containing the patterns of creation as they emerged "
            "from the “Great Void”.",
            items=(
                "Contains all five Platonic solids",
                "A blueprint of the universe",
                "Found in ancient temples worldwide",
                "Represents the interconnection of all life",
                "Contains the Tree of Life",
            ),
            sources=(CCW_COMPILATION, MELCHIZEDEK_1999),
        ),
        Section(
            "What the figure contains",
            Evidence.MATHEMATICS,
            "The Seed of Life (seven circles) and the vesica piscis lie inside it. Metatron's "
            "Cube joins the centres of thirteen circles — a centre and two hexagons at one and "
            "two units — which lie on the same lattice but reach twice as far as the "
            "nineteen-circle figure. Drawings of the cube, the octahedron and the star "
            "tetrahedron can be traced on those thirteen points. The dodecahedron and the "
            "icosahedron cannot, along any of their symmetry axes: seen along a three-fold "
            "axis the icosahedron's vertices lie at radii in the ratio 1/φ ≈ 0.618 and the "
            "dodecahedron's at 1/√2 ≈ 0.707, while the points offer only 1:2; along a "
            "five-fold axis the vertices are 72° apart, while the points are 60° apart.",
        ),
        Section(
            "History",
            Evidence.HISTORY,
            "Grids of overlapping circles are old and widespread. The red-ochre drawings on "
            "columns of the Osireion at Abydos are undated, most likely from the early "
            "centuries CE, and do not appear in Margaret Murray's 1904 survey of the temple. "
            "Leonardo da Vinci studied the pattern's proportions in the Codex Atlanticus. The "
            "name “Flower of Life” is modern, from Drunvalo Melchizedek's books.",
            sources=(MURRAY_1904, LEONARDO_CODEX_ATLANTICUS, MELCHIZEDEK_1999),
        ),
    ),
    related=("sacred_geometry:vesica_piscis", "sacred_geometry:merkaba"),
    corrections=(
        "“Contains all five Platonic solids” is kept as teaching and checked: two of the five "
        "cannot be drawn on Metatron's Cube along their symmetry axes.",
        "“Found at the Temple of Osiris, Egypt” now gives the dating uncertainty; "
        "“Forbidden City, China” and “various ancient sites worldwide” are left out until a "
        "documented source is found.",
        "“Contains Metatron's Cube” is made precise: the Cube's centres lie on the same "
        "lattice beyond the nineteen-circle figure.",
    ),
)

FIBONACCI_SPIRAL = _pattern(
    "fibonacci_spiral",
    "Fibonacci Spiral",
    "Golden spiral",
    "Quarter-circles drawn in squares whose sides follow the Fibonacci sequence 1, 1, 2, 3, "
    "5, 8, 13, 21, 34, 55, 89, 144 …, in which each number is the sum of the two before it. "
    "It approximates the golden spiral, a logarithmic spiral that widens by the golden ratio "
    "every quarter turn.",
    ("Fibonacci sequence", "Golden ratio", "Growth"),
    (
        esoteric(
            "Significance in esoteric teaching",
            items=(
                "Nature's growth pattern",
                "Represents organic, natural growth",
                "Found in human body proportions",
            ),
        ),
        Section(
            "Mathematics",
            Evidence.MATHEMATICS,
            "The ratio of consecutive Fibonacci numbers approaches φ ≈ 1.618, so the "
            "quarter-circle spiral approaches the golden spiral as the squares grow.",
            sources=(FIBONACCI_1202,),
        ),
        Section(
            "In nature",
            Evidence.ESTABLISHED_SCIENCE,
            "Sunflower seed heads usually show Fibonacci numbers of spirals: about four in "
            "five did in a large citizen-science sample, and the rest showed other patterns. "
            "Nautilus shells are logarithmic spirals, but their growth ratio is well below the "
            "golden one. Hurricane bands and galaxy arms are roughly logarithmic spirals with "
            "a wide range of pitch angles rather than one golden angle. Claims about human "
            "body proportions have not held up to measurement.",
            sources=(SWINTON_2016, FALBO_2005, MARKOWSKY_1992),
        ),
        Section(
            "History",
            Evidence.HISTORY,
            "Leonardo of Pisa posed the rabbit problem that produces the sequence in Liber "
            "Abaci (1202); Indian prosodists had described it centuries earlier.",
            sources=(FIBONACCI_1202,),
        ),
    ),
    facts=(
        Fact("Growth per quarter turn (golden spiral)", f"φ ≈ {PHI:.6f}", Evidence.MATHEMATICS),
    ),
    related=("sacred_geometry:golden_ratio",),
    corrections=(
        "The compilation called the Fibonacci spiral a logarithmic spiral with growth factor "
        "φ. That is the golden spiral; the Fibonacci spiral approximates it.",
        "“Appears in shells, hurricanes, galaxies” is replaced by what measurements show for each.",
    ),
)

TORUS = _pattern(
    "torus",
    "Torus",
    "Doughnut-shaped surface",
    "The surface traced by a circle of radius r revolving around an axis in its plane at "
    "distance R from its centre. With R > r it is a ring doughnut; with R < r it closes into "
    "an apple-like spindle torus.",
    ("Surface of revolution", "Energy flow", "Balance"),
    (
        esoteric(
            "Significance in esoteric teaching",
            "The torus is taught as a doughnut-shaped energy field surrounding all life forms "
            "and the most balanced, self-sustaining form of energy flow in the universe.",
            items=(
                "Energy flows in through one end, circulates and exits through the other",
                "Self-referencing and self-sustaining",
                "Said to surround the human heart, Earth and galaxies",
                "Represents balance between giving and receiving",
            ),
            sources=(CCW_COMPILATION, MCCRATY_2015),
        ),
        Section(
            "Geometry",
            Evidence.MATHEMATICS,
            "A ring torus has area 4π²Rr and encloses volume 2π²Rr².",
        ),
        Section(
            "What is measured",
            Evidence.ESTABLISHED_SCIENCE,
            "Earth's magnetic field is close to that of a dipole, whose field lines loop from "
            "one hemisphere to the other in nested shells, compressed on the day side and "
            "stretched on the night side by the solar wind. The heart's magnetic field, first "
            "recorded in 1963, is of the order of picoteslas at the chest, about a million "
            "times weaker than Earth's field, and falls off steeply with distance. A toroidal "
            "energy field around the heart or the body is a teaching, not a measurement.",
            sources=(BAULE_MCFEE_1963,),
        ),
    ),
    facts=(
        Fact("Area", "4π²Rr", Evidence.MATHEMATICS),
        Fact("Volume", "2π²Rr²", Evidence.MATHEMATICS),
    ),
    corrections=(
        "The examples “human heart's electromagnetic field”, “Earth's magnetic field”, "
        "“apple shape” and “galaxy structure” are replaced by what is measured, and the "
        "apple is identified as the spindle torus.",
    ),
)

MERKABA = _pattern(
    "merkaba",
    "Merkaba",
    "Star tetrahedron",
    "Two regular tetrahedra interpenetrating so that their eight vertices are the corners of "
    "a cube: the star tetrahedron, or stella octangula. The region they share is a regular "
    "octahedron.",
    ("Star tetrahedron", "Light body", "Integration of opposites"),
    (
        esoteric(
            "Significance in esoteric teaching",
            "The Merkaba is taught as a divine light vehicle used for ascension: one "
            "tetrahedron pointing up (masculine, electrical), one pointing down (feminine, "
            "magnetic), which spin when activated through meditation and conscious intention "
            "and form a field about 55 feet (17 m) across around the body.",
            items=(
                "A light, spirit and body vehicle",
                "Used in meditation for higher consciousness",
                "Represents the integration of opposites",
                "Associated with interdimensional travel",
            ),
            sources=(CCW_COMPILATION, MELCHIZEDEK_1999),
        ),
        Section(
            "Geometry",
            Evidence.MATHEMATICS,
            "Each tetrahedron takes alternate corners of the cube. Their edges are the "
            "diagonals of the cube's faces, and each crosses an edge of the other tetrahedron "
            "at its midpoint; those six crossing points are the vertices of the shared "
            "octahedron.",
            sources=(KEPLER_1619,),
        ),
        Section(
            "History",
            Evidence.HISTORY,
            "Merkabah, Hebrew for “chariot”, names the throne-chariot of Ezekiel's vision and "
            "the early Jewish mystical practice built on it. Kepler named the star "
            "tetrahedron stella octangula. The spinning light-body teaching is late "
            "twentieth-century, from Drunvalo Melchizedek; the field it describes has not "
            "been measured.",
            sources=(SCHOLEM_1941, KEPLER_1619, MELCHIZEDEK_1999),
        ),
    ),
    related=("sacred_geometry:flower_of_life",),
    corrections=(
        "“Said to extend 55 feet around the human body” is corrected to the teaching's own "
        "figure, a field 55 feet in diameter.",
        "“A three-dimensional Star of David” is replaced by the geometric name of the solid.",
    ),
)

GOLDEN_RATIO = _pattern(
    "golden_ratio",
    "Golden Ratio (Phi)",
    "φ",
    "Two quantities a > b are in the golden ratio when a/b = (a + b)/a. That ratio is "
    "φ = (1 + √5)/2 ≈ 1.618033988749894848204586834…",
    ("Phi", "Divine proportion", "Fibonacci"),
    (
        esoteric(
            "Significance in esoteric teaching",
            "The golden ratio is taught as the divine proportion, representing perfect harmony "
            "and beauty.",
            items=(
                "Found throughout the human body",
                "Used in classical art and architecture",
                "Appears in DNA structure",
                "Related to the Fibonacci sequence",
                "Considered aesthetically perfect",
            ),
        ),
        Section(
            "Mathematics",
            Evidence.MATHEMATICS,
            "φ is the positive root of x² = x + 1, so φ² = φ + 1 and 1/φ = φ − 1 ≈ 0.618. "
            "Euclid called the division “extreme and mean ratio”. Ratios of consecutive "
            "Fibonacci numbers approach φ.",
            sources=(EUCLID_ELEMENTS,),
        ),
        Section(
            "What measurements show",
            Evidence.ESTABLISHED_SCIENCE,
            "Claims that the Parthenon, the human face or Leonardo's Vitruvian Man embody φ "
            "do not survive measurement; the Vitruvian Man follows the whole-number "
            "proportions Vitruvius gave. B-DNA repeats about every 34 Å along a helix about "
            "20 Å wide, a ratio near 1.7; the often quoted 34:21 rounds the width up. "
            "Experiments on whether people prefer golden rectangles, begun by Fechner in the "
            "1870s, have given mixed results.",
            sources=(MARKOWSKY_1992, VITRUVIUS, WATSON_CRICK_1953, FECHNER_1876),
        ),
        Section(
            "History",
            Evidence.HISTORY,
            "The name “divine proportion” comes from Luca Pacioli's De divina proportione "
            "(1509), illustrated by Leonardo da Vinci.",
            sources=(PACIOLI_1509,),
        ),
    ),
    facts=(
        Fact("Value", "1.618033988749894848204586834…", Evidence.MATHEMATICS),
        Fact("Inverse", "0.618033988749894848204586834… (φ − 1)", Evidence.MATHEMATICS),
    ),
    related=("sacred_geometry:fibonacci_spiral",),
    corrections=(
        "The examples “human face proportions”, “Parthenon architecture”, “Da Vinci's "
        "Vitruvian Man” and “DNA molecule structure” are kept as claims and set against what "
        "measurements show.",
    ),
)

SACRED_GEOMETRY_ENTRIES: tuple[Entry, ...] = (
    VESICA_PISCIS,
    FLOWER_OF_LIFE,
    FIBONACCI_SPIRAL,
    TORUS,
    MERKABA,
    GOLDEN_RATIO,
)
