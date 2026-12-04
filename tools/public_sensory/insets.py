# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Regional zoom insets payload assembly and fail-closed validation
"""Assemble and validate the ``fluctara.sensory-insets.v1`` regional zoom plates payload."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from fluctara.devices.catalog import IntegrationStatus
from tools.public_sensory.insets_plates import (
    INSET_PLATES,
    MIN_LABEL_VERTICAL_GAP,
    PLATE_ORDER,
    WHOLE_BODY_RETICLES,
)
from tools.public_sensory.insets_sites import REGIONAL_SITE_COUNT, REGIONAL_SITE_SPECS
from tools.public_sensory_content import INTERFACE_SPECS, InterfaceSpec

INSETS_SCHEMA_VERSION: Final[str] = "fluctara.sensory-insets.v1"
INSETS_DISCLAIMER: Final[str] = (
    "Regional zoom plates and extended anatomical or room modalities are shown for "
    "sensor-placement orientation and architectural transparency. Planned modalities "
    "are not integrated yet; Fluctara is not a medical device."
)


def build_insets_payload(
    interfaces: Sequence[InterfaceSpec] = INTERFACE_SPECS,
) -> dict[str, object]:
    """Build the validated ``fluctara.sensory-insets.v1`` payload for ``sensory-data.js``."""

    payload: dict[str, object] = {
        "schema": INSETS_SCHEMA_VERSION,
        "disclaimer": INSETS_DISCLAIMER,
        "counts": {
            "whole_body": len(interfaces),
            "regional_and_ambient": len(REGIONAL_SITE_SPECS),
            "total_mapped": len(interfaces) + len(REGIONAL_SITE_SPECS),
            "plates": len(INSET_PLATES),
        },
        "reticles_front": [reticle.to_dict() for reticle in WHOLE_BODY_RETICLES],
        "plates": [plate.to_dict() for plate in INSET_PLATES],
        "regional_sites": [spec.to_inspector_dict() for spec in REGIONAL_SITE_SPECS],
    }
    validate_insets_payload(payload, interfaces=interfaces)
    return payload


def _validate_regional_sites(
    raw_sites: object,
    whole_body_ids: set[str],
) -> set[str]:
    if not isinstance(raw_sites, Sequence) or isinstance(raw_sites, str):
        raise ValueError("insets.regional_sites must be a sequence")
    seen_ids: set[str] = set()
    for item in raw_sites:
        if not isinstance(item, Mapping):
            raise ValueError("every insets.regional_sites entry must be a mapping")
        sid = str(item.get("id", ""))
        if not sid or sid in seen_ids or sid in whole_body_ids:
            raise ValueError(f"regional site id {sid!r} is empty, duplicate, or collides")
        if item.get("status") != "planned" or (
            item.get("catalog_status") != IntegrationStatus.NOT_INTEGRATED.value
        ):
            raise ValueError(f"regional site {sid!r} must stay honestly marked as planned")
        if not str(item.get("citation", "")).strip():
            raise ValueError(f"regional site {sid!r} requires a primary citation")
        seen_ids.add(sid)
    if len(seen_ids) != REGIONAL_SITE_COUNT:
        raise ValueError(
            f"expected exactly {REGIONAL_SITE_COUNT} regional sites, got {len(seen_ids)}"
        )
    return seen_ids


def _validate_plate_pins(
    plate_id: str,
    raw_pins: object,
    whole_body_ids: set[str],
    regional_ids: set[str],
) -> set[str]:
    if not isinstance(raw_pins, Sequence) or isinstance(raw_pins, str) or not raw_pins:
        raise ValueError(f"inset plate {plate_id!r} requires non-empty pins")
    covered: set[str] = set()
    side_ys: dict[str, list[float]] = {"end": [], "start": []}
    for pin in raw_pins:
        if not isinstance(pin, Mapping):
            raise ValueError(f"inset plate {plate_id!r} pin must be a mapping")
        sid = str(pin.get("site_id", ""))
        is_reg = bool(pin.get("is_regional"))
        expected_pool = regional_ids if is_reg else whole_body_ids
        if sid not in expected_pool:
            raise ValueError(f"inset plate {plate_id!r} pin references unknown site {sid!r}")
        x_val = pin.get("x")
        y_val = pin.get("y")
        ly_val = pin.get("ly")
        align = str(pin.get("align", ""))
        if (
            not isinstance(x_val, (int, float))
            or not isinstance(y_val, (int, float))
            or not isinstance(ly_val, (int, float))
            or not (140.0 <= float(x_val) <= 320.0)
            or not (16.0 <= float(y_val) <= 308.0)
            or align not in side_ys
        ):
            raise ValueError(f"inset plate {plate_id!r} pin {sid!r} geometry out of bounds")
        side_ys[align].append(float(ly_val))
        covered.add(sid)
    for align, ys in side_ys.items():
        ys_sorted = sorted(ys)
        for idx in range(len(ys_sorted) - 1):
            if ys_sorted[idx + 1] - ys_sorted[idx] < MIN_LABEL_VERTICAL_GAP:
                raise ValueError(
                    f"inset plate {plate_id!r} ({align}) label spacing < {MIN_LABEL_VERTICAL_GAP}"
                )
    return covered


def validate_insets_payload(
    payload: Mapping[str, object],
    *,
    interfaces: Sequence[InterfaceSpec] = INTERFACE_SPECS,
) -> None:
    """Refuse malformed schemas, missing sites, status inflation, or overlapping zoom pins."""

    if payload.get("schema") != INSETS_SCHEMA_VERSION:
        raise ValueError(f"insets.schema must equal {INSETS_SCHEMA_VERSION!r}")
    if "not a medical device" not in str(payload.get("disclaimer", "")).lower():
        raise ValueError("insets.disclaimer must state the non-medical limit explicitly")

    whole_body_ids = {spec.id for spec in interfaces}
    regional_ids = _validate_regional_sites(payload.get("regional_sites"), whole_body_ids)

    counts = payload.get("counts")
    if not isinstance(counts, Mapping) or counts.get("total_mapped") != (
        len(whole_body_ids) + len(regional_ids)
    ):
        raise ValueError("insets.counts.total_mapped must equal whole_body + regional_and_ambient")

    plates = payload.get("plates")
    if not isinstance(plates, Sequence) or isinstance(plates, str):
        raise ValueError("insets.plates must be a sequence")
    seen_plates: list[str] = []
    all_covered: set[str] = set()
    for plate in plates:
        if not isinstance(plate, Mapping):
            raise ValueError("every insets.plates entry must be a mapping")
        pid = str(plate.get("id", ""))
        if (
            not str(plate.get("outline_path", "")).strip()
            or not str(plate.get("citation", "")).strip()
        ):
            raise ValueError(f"inset plate {pid!r} requires non-empty outline_path and citation")
        all_covered.update(
            _validate_plate_pins(pid, plate.get("pins"), whole_body_ids, regional_ids)
        )
        seen_plates.append(pid)

    if tuple(seen_plates) != PLATE_ORDER:
        raise ValueError(f"insets.plates must match {PLATE_ORDER}, got {seen_plates}")
    expected_all = whole_body_ids | regional_ids
    if all_covered != expected_all:
        missing = sorted(expected_all - all_covered)
        raise ValueError(f"insets plates omit mapped sites: {missing}")
