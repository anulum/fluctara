# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Physical constants come from one named source
"""Physical constants keep their defining values and are typed in one place only."""

from __future__ import annotations

import re
from fractions import Fraction
from pathlib import Path

from fluctara import constants

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "fluctara"
SPATIAL_RS = ROOT / "fluctara-rs" / "crates" / "fluctara-audio" / "src" / "spatial.rs"
TYPED_ELSEWHERE = re.compile(r"(?<![\w.])(?:343\.0|149_?597_?870\.7|173\.14463\d*)(?![\w])")


def test_exact_values_match_their_definitions() -> None:
    """SI and IAU fix these values exactly; CODATA 2022 lists the SI ones unchanged."""
    assert constants.SPEED_OF_LIGHT_M_S == 299_792_458
    assert constants.STANDARD_GRAVITY_M_S2 == 9.80665
    assert constants.ASTRONOMICAL_UNIT_M == 149_597_870_700
    assert constants.ASTRONOMICAL_UNIT_KM == 149_597_870.7
    assert constants.SECONDS_PER_DAY == 24 * 60 * 60


def test_light_time_is_derived_from_the_exact_values() -> None:
    """One day of light travel is c times a day over the astronomical unit, to the last bit."""
    exact = Fraction(299_792_458 * 86_400, 149_597_870_700)
    assert float(exact) == constants.LIGHT_AU_PER_DAY
    assert abs(constants.LIGHT_AU_PER_DAY - 173.14463267424034) < 1e-12


def test_the_native_spatial_model_uses_the_same_speed_of_sound() -> None:
    """The Rust spatial audio model and the Python models assume one speed of sound."""
    declared = re.search(r"const SPEED_OF_SOUND: f64 = ([0-9.]+);", SPATIAL_RS.read_text())
    assert declared is not None
    assert float(declared.group(1)) == constants.SPEED_OF_SOUND_AIR_M_S


def test_no_module_types_a_constant_the_constants_module_defines() -> None:
    """Modules import the constants instead of repeating their values."""
    offenders = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in sorted(SOURCE.rglob("*.py"))
        if path.name != "constants.py"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if TYPED_ELSEWHERE.search(line.split("#", 1)[0])
    ]
    assert offenders == []


def test_the_scan_finds_a_repeated_constant() -> None:
    """The pattern catches the typed forms and ignores longer numbers that contain them."""
    for line in (
        "k = f / 343.0",
        "AU = 149597870.7",
        "AU = 149_597_870.7",
        "c = 173.1446326846693",
    ):
        assert TYPED_ELSEWHERE.search(line), line
    for line in ("x = 1343.0", "y = 343.01", "z = constants.SPEED_OF_SOUND_AIR_M_S"):
        assert not TYPED_ELSEWHERE.search(line), line
