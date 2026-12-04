# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit tests for regional anatomical zoom plates and 32-site expansion
"""Verify 100% branch coverage, 32-site honesty, non-overlapping zoom pins, and strict CSP."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from tools.public_sensory import build_insets_payload, validate_insets_payload
from tools.public_sensory.insets import INSETS_SCHEMA_VERSION
from tools.public_sensory.insets_plates import INSET_PLATES, PLATE_ORDER
from tools.public_sensory.insets_sites import (
    REGIONAL_SITE_COUNT,
    REGIONAL_SITE_SPECS,
    TOTAL_MAPPED_SITE_COUNT,
    WHOLE_BODY_SITE_COUNT,
)
from tools.public_sensory_content import INTERFACE_SPECS
from tools.public_sensory_site import SensorySiteError, build_snapshot, validate_snapshot

SENSORY_INSETS_JS = Path("docs/site/js/sensory-insets.js")


def _clone_insets() -> dict[str, Any]:
    return copy.deepcopy(build_insets_payload())


def test_insets_payload_covers_all_32_sites_honestly_and_obeys_strict_csp() -> None:
    """All 19 whole-body + 13 regional/ambient = 32 sites are covered with honest planned status."""

    payload = build_insets_payload()
    validate_insets_payload(payload)

    assert payload["schema"] == INSETS_SCHEMA_VERSION
    assert len(INTERFACE_SPECS) == WHOLE_BODY_SITE_COUNT == 19
    assert len(REGIONAL_SITE_SPECS) == REGIONAL_SITE_COUNT == 13
    assert TOTAL_MAPPED_SITE_COUNT == 32
    assert tuple(plate.id for plate in INSET_PLATES) == PLATE_ORDER

    counts = payload["counts"]
    assert isinstance(counts, Mapping)
    assert counts["whole_body"] == 19
    assert counts["regional_and_ambient"] == 13
    assert counts["total_mapped"] == 32
    assert counts["plates"] == 3

    plates = payload["plates"]
    assert isinstance(plates, Sequence)
    pin_counts = {str(p["id"]): len(p["pins"]) for p in plates if isinstance(p, Mapping)}
    assert pin_counts == {
        "cranial-auricular": 14,
        "thorax-epigastrium": 8,
        "distal-ambient": 10,
    }

    regional = payload["regional_sites"]
    assert isinstance(regional, Sequence)
    all_citations = " ".join(str(r["citation"]) for r in regional if isinstance(r, Mapping))
    for author in ("Looney", "Joshi", "Hermens", "Inan", "Wolpert", "Boucsein", "Winter", "Pino"):
        assert author in all_citations

    # Client inset controller obeys strict CSP (zero network calls, zero innerHTML, zero .style).
    source = SENSORY_INSETS_JS.read_text(encoding="utf-8")
    for forbidden in (
        "fetch(",
        "XMLHttpRequest",
        "WebSocket",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        ".style.",
        "setAttribute('style'",
        'setAttribute("style"',
    ):
        assert forbidden not in source, f"forbidden strict-CSP pattern in JS: {forbidden}"


def test_validate_insets_payload_refuses_every_malformed_inflated_or_overlapping_case() -> None:
    """Every refusal branch in ``validate_insets_payload`` fails closed with an exact error."""

    bad_schema = _clone_insets()
    bad_schema["schema"] = "fluctara.sensory-insets.v0"
    with pytest.raises(ValueError, match="insets.schema must equal"):
        validate_insets_payload(bad_schema)

    bad_disc = _clone_insets()
    bad_disc["disclaimer"] = "clinical diagnostic zoom"
    with pytest.raises(ValueError, match="non-medical limit"):
        validate_insets_payload(bad_disc)

    bad_reg_type = _clone_insets()
    bad_reg_type["regional_sites"] = "bad"
    with pytest.raises(ValueError, match="insets.regional_sites must be a sequence"):
        validate_insets_payload(bad_reg_type)

    bad_reg_entry = _clone_insets()
    bad_reg_entry["regional_sites"] = ["bad"]
    with pytest.raises(ValueError, match="every insets.regional_sites entry must be a mapping"):
        validate_insets_payload(bad_reg_entry)

    bad_reg_collide = _clone_insets()
    bad_reg_collide["regional_sites"][0]["id"] = "scalp-eeg"
    with pytest.raises(ValueError, match="empty, duplicate, or collides"):
        validate_insets_payload(bad_reg_collide)

    bad_reg_promoted = _clone_insets()
    bad_reg_promoted["regional_sites"][0]["status"] = "works_today"
    with pytest.raises(ValueError, match="honestly marked as planned"):
        validate_insets_payload(bad_reg_promoted)

    bad_reg_cite = _clone_insets()
    bad_reg_cite["regional_sites"][0]["citation"] = "  "
    with pytest.raises(ValueError, match="requires a primary citation"):
        validate_insets_payload(bad_reg_cite)

    bad_reg_short = _clone_insets()
    bad_reg_short["regional_sites"] = bad_reg_short["regional_sites"][:5]
    with pytest.raises(ValueError, match="expected exactly 13 regional sites"):
        validate_insets_payload(bad_reg_short)

    bad_counts = _clone_insets()
    bad_counts["counts"] = {"total_mapped": 19}
    with pytest.raises(ValueError, match="total_mapped must equal"):
        validate_insets_payload(bad_counts)

    bad_plates_type = _clone_insets()
    bad_plates_type["plates"] = "bad"
    with pytest.raises(ValueError, match="insets.plates must be a sequence"):
        validate_insets_payload(bad_plates_type)

    bad_plate_entry = _clone_insets()
    bad_plate_entry["plates"] = ["bad"]
    with pytest.raises(ValueError, match="every insets.plates entry must be a mapping"):
        validate_insets_payload(bad_plate_entry)

    bad_plate_outline = _clone_insets()
    bad_plate_outline["plates"][0]["outline_path"] = " "
    with pytest.raises(ValueError, match="requires non-empty outline_path and citation"):
        validate_insets_payload(bad_plate_outline)

    bad_pins_empty = _clone_insets()
    bad_pins_empty["plates"][0]["pins"] = []
    with pytest.raises(ValueError, match="requires non-empty pins"):
        validate_insets_payload(bad_pins_empty)

    bad_pin_entry = _clone_insets()
    bad_pin_entry["plates"][0]["pins"] = ["bad"]
    with pytest.raises(ValueError, match="pin must be a mapping"):
        validate_insets_payload(bad_pin_entry)

    bad_pin_site = _clone_insets()
    bad_pin_site["plates"][0]["pins"][0]["site_id"] = "nonexistent-site"
    with pytest.raises(ValueError, match="references unknown site"):
        validate_insets_payload(bad_pin_site)

    bad_pin_bounds = _clone_insets()
    bad_pin_bounds["plates"][0]["pins"][0]["x"] = 410.0
    with pytest.raises(ValueError, match="geometry out of bounds"):
        validate_insets_payload(bad_pin_bounds)

    bad_pin_overlap = _clone_insets()
    bad_pin_overlap["plates"][0]["pins"][1]["ly"] = bad_pin_overlap["plates"][0]["pins"][0]["ly"]
    with pytest.raises(ValueError, match="label spacing <"):
        validate_insets_payload(bad_pin_overlap)

    bad_plate_order = _clone_insets()
    bad_plate_order["plates"] = list(reversed(bad_plate_order["plates"]))
    with pytest.raises(ValueError, match="insets.plates must match"):
        validate_insets_payload(bad_plate_order)

    bad_plate_missing_site = _clone_insets()
    bad_plate_missing_site["plates"][2]["pins"] = bad_plate_missing_site["plates"][2]["pins"][:-1]
    with pytest.raises(ValueError, match="omit mapped sites"):
        validate_insets_payload(bad_plate_missing_site)

    # Verify validate_snapshot wraps insets failures into SensorySiteError.
    snapshot = build_snapshot()
    with pytest.raises(SensorySiteError, match="insets must be a mapping"):
        validate_snapshot({**snapshot, "insets": "bad"})
    with pytest.raises(SensorySiteError, match="insets.schema must equal"):
        validate_snapshot({**snapshot, "insets": bad_schema})
