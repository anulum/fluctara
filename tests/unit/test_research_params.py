# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Research Params

from __future__ import annotations

from fluctara.personalization.research_params import (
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
