# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Research Params

from __future__ import annotations

import math

import pytest

from fluctara.personalization.research_params import (
    BEAT_MIN,
    EVIDENCE_PRESETS,
    check_contraindications,
    select_optimal_carrier,
    validate_carrier_beat,
)


def test_ten_evidence_presets() -> None:
    assert len(EVIDENCE_PRESETS) == 10


def test_preset_fields() -> None:
    p = EVIDENCE_PRESETS["sleep_induction"]
    assert p.beat_hz == 2.0
    assert p.noise_type == "brown"
    assert p.evidence.value == "moderate"


def test_select_carrier_gamma() -> None:
    assert select_optimal_carrier(35.0) == 340.0


def test_select_carrier_delta() -> None:
    assert select_optimal_carrier(2.0) == 300.0


def test_select_carrier_theta() -> None:
    assert select_optimal_carrier(6.0) == 250.0


def test_select_carrier_alpha() -> None:
    assert select_optimal_carrier(10.0) == 300.0


def test_validate_valid_combo() -> None:
    valid, warnings = validate_carrier_beat(300.0, 10.0)
    assert valid is True
    assert warnings == []


def test_validate_carrier_too_low() -> None:
    valid, warnings = validate_carrier_beat(50.0, 10.0)
    assert valid is False
    assert len(warnings) > 0


def test_validate_carrier_too_high() -> None:
    valid, warnings = validate_carrier_beat(1_200.0, 10.0)

    assert valid is False
    assert any("above maximum" in warning for warning in warnings)
    assert any("outside optimal range" in warning for warning in warnings)


def test_validate_beat_too_high() -> None:
    valid, warnings = validate_carrier_beat(300.0, 50.0)
    assert valid is False


@pytest.mark.parametrize("beat_hz", [-5.0, 0.0, 0.05])
def test_validate_beat_below_the_generators_minimum(beat_hz: float) -> None:
    """A beat under 0.1 Hz, zero or negative, is a pure carrier, not a valid beat."""
    valid, warnings = validate_carrier_beat(300.0, beat_hz)
    assert valid is False
    assert warnings == [f"Beat {beat_hz} Hz below the 0.1 Hz minimum: a pure carrier with no beat"]


def test_validate_beat_at_the_generators_minimum() -> None:
    """The lowest beat the generators render is valid with an optimal carrier."""
    assert validate_carrier_beat(300.0, BEAT_MIN) == (True, [])


@pytest.mark.parametrize(
    ("carrier_hz", "beat_hz"), [(math.nan, 10.0), (300.0, math.inf), (-math.inf, 10.0)]
)
def test_validate_refuses_non_finite_frequencies(carrier_hz: float, beat_hz: float) -> None:
    """A non-finite frequency is refused outright, whatever the other one is."""
    assert validate_carrier_beat(carrier_hz, beat_hz) == (
        False,
        ["Carrier and beat must be finite frequencies"],
    )


def test_beat_minimum_equals_the_generators_lower_bound() -> None:
    """The validator's minimum is the lowest beat the binaural generator accepts."""
    from annotated_types import Ge

    from fluctara.api.v1.audio import BinauralRequest

    bounds = [m.ge for m in BinauralRequest.model_fields["beat_hz"].metadata if isinstance(m, Ge)]
    assert bounds == [BEAT_MIN]


def test_contraindications_safe() -> None:
    safe, warnings = check_contraindications({"pregnancy": False})
    assert safe is True
    assert warnings == []


def test_contraindications_absolute() -> None:
    safe, warnings = check_contraindications({"active_seizure_disorder": True})
    assert safe is False
    assert "ABSOLUTE" in warnings[0]


def test_contraindications_relative() -> None:
    safe, warnings = check_contraindications({"pregnancy": True})
    assert safe is True
    assert len(warnings) == 1
    assert "RELATIVE" in warnings[0]
