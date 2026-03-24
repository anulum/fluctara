# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.personalization.research_params import (
    EVIDENCE_PRESETS,
    check_contraindications,
    select_optimal_carrier,
    validate_carrier_beat,
)


def test_ten_evidence_presets():
    assert len(EVIDENCE_PRESETS) == 10


def test_preset_fields():
    p = EVIDENCE_PRESETS["sleep_induction"]
    assert p.beat_hz == 2.0
    assert p.noise_type == "brown"
    assert p.evidence.value == "moderate"


def test_select_carrier_gamma():
    assert select_optimal_carrier(35.0) == 340.0


def test_select_carrier_theta():
    assert select_optimal_carrier(6.0) == 250.0


def test_select_carrier_alpha():
    assert select_optimal_carrier(10.0) == 300.0


def test_validate_valid_combo():
    valid, warnings = validate_carrier_beat(300.0, 10.0)
    assert valid is True
    assert warnings == []


def test_validate_carrier_too_low():
    valid, warnings = validate_carrier_beat(50.0, 10.0)
    assert valid is False
    assert len(warnings) > 0


def test_validate_beat_too_high():
    valid, warnings = validate_carrier_beat(300.0, 50.0)
    assert valid is False


def test_contraindications_safe():
    safe, warnings = check_contraindications({"pregnancy": False})
    assert safe is True
    assert warnings == []


def test_contraindications_absolute():
    safe, warnings = check_contraindications({"active_seizure_disorder": True})
    assert safe is False
    assert "ABSOLUTE" in warnings[0]


def test_contraindications_relative():
    safe, warnings = check_contraindications({"pregnancy": True})
    assert safe is True
    assert len(warnings) == 1
    assert "RELATIVE" in warnings[0]
