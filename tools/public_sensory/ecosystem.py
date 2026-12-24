# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware ecosystem payload projection and fail-closed validation
"""Project and validate the descriptive universal sensorics ecosystem payload."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Literal

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceInfo,
    DeviceType,
    IntegrationStatus,
)
from tools.public_sensory.ecosystem_dataset import (
    DEFAULT_ECOSYSTEM_DATA_PATH,
    ECOSYSTEM_DISCLAIMER,
    ECOSYSTEM_SCHEMA_VERSION,
    EXCLUDED_BOUNDARY_SEGMENTS,
    EXCLUDED_BOUNDARY_TOKEN_RE,
    EXPECTED_ACCESS_TIER_IDS,
    EXPECTED_ACTUATION_MODALITY_COUNT,
    EXPECTED_SEGMENT_COUNT,
    EXPECTED_SENSING_MODALITY_COUNT,
    MANUFACTURER_ALLOWED_KEYS,
    MANUFACTURER_REQUIRED_KEYS,
    MIN_MANUFACTURER_COUNT,
    MODALITY_KEYS,
    PROHIBITED_INTERNAL_CODE_RE,
    PUBLISHED_PAYLOAD_KEYS,
    SHIPPED_RUNTIME_CAPABILITIES,
    load_ecosystem_dataset,
)
from tools.public_sensory.insets_sites import REGIONAL_SITE_SPECS
from tools.public_sensory_content import (
    INTERFACE_SPECS,
    MANUFACTURER_LINKS,
    NON_PRODUCT_CATALOG_DEVICES,
    ManufacturerLink,
)


def _all_mapped_site_ids() -> frozenset[str]:
    """Return the exact union of all mapped whole-body and regional/ambient site IDs."""

    return frozenset(spec.id for spec in INTERFACE_SPECS) | frozenset(
        spec.id for spec in REGIONAL_SITE_SPECS
    )


def build_ecosystem_payload(
    *,
    data_path: Path = DEFAULT_ECOSYSTEM_DATA_PATH,
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
    all_site_ids: Collection[str] | None = None,
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
) -> dict[str, object]:
    """Assemble and validate the descriptive universal hardware ecosystem reference payload."""

    dataset = load_ecosystem_dataset(data_path)
    valid_sites = frozenset(all_site_ids) if all_site_ids is not None else _all_mapped_site_ids()
    raw_mfrs = dataset["manufacturers"]
    tier_counts: dict[str, int] = {
        tier_id: 0
        for tier_id in ("works_today", "open_bridge", "planned_sdk_oauth", "excluded_boundary")
    }
    if isinstance(raw_mfrs, Sequence) and not isinstance(raw_mfrs, str):
        for entry in raw_mfrs:
            if isinstance(entry, Mapping):
                tier = str(entry.get("access_tier", ""))
                if tier in tier_counts:
                    tier_counts[tier] += 1
    total_mfrs = (
        len(raw_mfrs) if isinstance(raw_mfrs, Sequence) and not isinstance(raw_mfrs, str) else 0
    )
    raw_segs = dataset["segments"]
    total_segs = (
        len(raw_segs) if isinstance(raw_segs, Sequence) and not isinstance(raw_segs, str) else 0
    )
    excluded_count = tier_counts["excluded_boundary"]

    payload: dict[str, object] = {
        "schema": dataset["schema"],
        "disclaimer": ECOSYSTEM_DISCLAIMER,
        "summary_counts": {
            "total_manufacturers": total_mfrs,
            "total_segments": total_segs,
            "sensing_modalities": EXPECTED_SENSING_MODALITY_COUNT,
            "actuation_modalities": EXPECTED_ACTUATION_MODALITY_COUNT,
            "in_sensory_scope": total_mfrs - excluded_count,
            "excluded_boundary": excluded_count,
            "by_access_tier": tier_counts,
        },
        "access_tiers": dataset["access_tiers"],
        "segments": dataset["segments"],
        "manufacturers": dataset["manufacturers"],
        "sensing_modalities": dataset["sensing_modalities"],
        "actuation_modalities": dataset["actuation_modalities"],
    }
    validate_ecosystem_payload(payload, catalog=catalog, all_site_ids=valid_sites, links=links)
    return payload


def _contains_excluded_boundary_token(values: Sequence[str]) -> str | None:
    """Return the first excluded-boundary modality token found in ``values``, if any."""

    match = EXCLUDED_BOUNDARY_TOKEN_RE.search(" ".join(values))
    return match.group(1) if match is not None else None


def _validate_manufacturer_record(
    item: object,
    *,
    seen_ids: set[str],
    segment_ids: frozenset[str],
    tier_ids: frozenset[str],
    valid_sites: frozenset[str],
    catalog: Mapping[DeviceType, DeviceInfo],
) -> tuple[str, set[str]]:
    """Validate one manufacturer entry and return ``(access_tier, catalog_dts)``."""

    if not isinstance(item, Mapping):
        raise ValueError("every ecosystem manufacturer entry must be a mapping")
    keys = set(item.keys())
    if not keys >= MANUFACTURER_REQUIRED_KEYS or not keys <= MANUFACTURER_ALLOWED_KEYS:
        raise ValueError(f"manufacturer keys invalid: {sorted(keys)}")

    mid = str(item.get("id", ""))
    if not mid or mid in seen_ids:
        raise ValueError(f"duplicate or empty ecosystem manufacturer id: {mid!r}")
    seen_ids.add(mid)

    seg = str(item.get("segment", ""))
    if seg not in segment_ids:
        raise ValueError(f"manufacturer {mid!r} references unknown segment {seg!r}")

    tier = str(item.get("access_tier", ""))
    if tier not in tier_ids:
        raise ValueError(f"manufacturer {mid!r} references unknown access_tier {tier!r}")

    raw_sites = item.get("site_ids")
    if not isinstance(raw_sites, Sequence) or isinstance(raw_sites, str) or not raw_sites:
        raise ValueError(f"manufacturer {mid!r} must map to at least one site_id")
    for site_id in raw_sites:
        if str(site_id) not in valid_sites:
            raise ValueError(f"manufacturer {mid!r} references unknown site_id {site_id!r}")

    raw_mods = item.get("modalities")
    if not isinstance(raw_mods, Sequence) or isinstance(raw_mods, str) or not raw_mods:
        raise ValueError(f"manufacturer {mid!r} must declare at least one modality")
    mods = [str(m) for m in raw_mods]

    note = str(item.get("qualification_note", "")).strip()
    if not note:
        raise ValueError(f"manufacturer {mid!r} missing qualification_note")
    if "hardware qualified" in note.lower() and "not" not in note.lower():
        raise ValueError(f"manufacturer {mid!r} must not claim unverified hardware qualification")

    boundary_tok = _contains_excluded_boundary_token(mods)
    if (seg in EXCLUDED_BOUNDARY_SEGMENTS or boundary_tok is not None) and (
        tier != "excluded_boundary"
    ):
        raise ValueError(
            f"manufacturer {mid!r} carries excluded-boundary segment/modality "
            f"({seg!r}, {boundary_tok!r}) and must remain in excluded_boundary"
        )

    raw_dts = item.get("catalog_device_types", ())
    if not isinstance(raw_dts, Sequence) or isinstance(raw_dts, str):
        raise ValueError(f"manufacturer {mid!r} catalog_device_types must be a sequence")
    linked_dts: set[str] = set()
    has_implemented_adapter = False
    for raw_dt in raw_dts:
        dt = DeviceType(str(raw_dt))
        if dt not in catalog:
            raise ValueError(f"manufacturer {mid!r} references unknown DeviceType {raw_dt!r}")
        if dt.value in linked_dts:
            raise ValueError(f"manufacturer {mid!r} repeats DeviceType {raw_dt!r}")
        linked_dts.add(dt.value)
        if catalog[dt].integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED:
            has_implemented_adapter = True

    if tier == "works_today":
        rt_cap = item.get("runtime_capability")
        if not has_implemented_adapter and rt_cap not in SHIPPED_RUNTIME_CAPABILITIES:
            raise ValueError(
                f"manufacturer {mid!r} cannot claim works_today without an implemented "
                "catalogue adapter or shipped runtime capability"
            )
    return tier, linked_dts


def _validate_modality_list(
    raw: object,
    *,
    expected_kind: Literal["sensing", "actuation"],
    expected_count: int,
    valid_sites: frozenset[str],
) -> None:
    """Validate one sensing or actuation modality sequence for completeness and boundary rules."""

    if not isinstance(raw, Sequence) or isinstance(raw, str) or len(raw) != expected_count:
        raise ValueError(f"ecosystem.{expected_kind}_modalities must contain {expected_count} rows")
    seen: set[str] = set()
    for row in raw:
        if not isinstance(row, Mapping):
            raise ValueError(f"every {expected_kind} modality row must be a mapping")
        if set(row.keys()) != MODALITY_KEYS:
            raise ValueError(f"{expected_kind} modality keys drifted: {sorted(row.keys())}")
        mid = str(row.get("id", ""))
        if not mid or mid in seen:
            raise ValueError(f"duplicate or empty {expected_kind} modality id: {mid!r}")
        seen.add(mid)
        if row.get("kind") != expected_kind:
            raise ValueError(f"modality {mid!r} kind mismatch")
        site_id = str(row.get("site_id", ""))
        if site_id not in valid_sites:
            raise ValueError(f"modality {mid!r} references unknown site_id {site_id!r}")
        status = str(row.get("status", ""))
        if status not in {"works_today", "planned", "excluded_boundary"}:
            raise ValueError(f"modality {mid!r} has invalid status {status!r}")
        tok = _contains_excluded_boundary_token([str(row.get("name", ""))])
        if tok is not None and status != "excluded_boundary":
            raise ValueError(f"modality {mid!r} ({tok!r}) must remain marked excluded_boundary")


def validate_ecosystem_payload(
    ecosystem: Mapping[str, object],
    *,
    catalog: Mapping[DeviceType, DeviceInfo] = DEVICE_CATALOG,
    all_site_ids: Collection[str] | None = None,
    links: Mapping[DeviceType, ManufacturerLink] = MANUFACTURER_LINKS,
) -> None:
    """Fail-closed validation for schema, honesty, non-invasive boundaries, and public hygiene."""

    if set(ecosystem.keys()) != PUBLISHED_PAYLOAD_KEYS:
        raise ValueError(f"ecosystem keys drifted: {sorted(ecosystem.keys())}")

    if ecosystem.get("schema") != ECOSYSTEM_SCHEMA_VERSION:
        raise ValueError(f"ecosystem.schema must equal {ECOSYSTEM_SCHEMA_VERSION!r}")

    disclaimer = str(ecosystem.get("disclaimer", "")).lower()
    if "not a medical device" not in disclaimer or "no vendor endorsement" not in disclaimer:
        raise ValueError("ecosystem.disclaimer must state non-medical and non-endorsement bounds")

    dumped = json.dumps(ecosystem, ensure_ascii=False)
    leaked = PROHIBITED_INTERNAL_CODE_RE.search(dumped)
    if leaked is not None:
        raise ValueError(f"prohibited internal code leaked into ecosystem: {leaked.group(0)!r}")

    valid_sites = frozenset(all_site_ids) if all_site_ids is not None else _all_mapped_site_ids()
    tiers_raw = ecosystem.get("access_tiers")
    if not isinstance(tiers_raw, Sequence) or isinstance(tiers_raw, str):
        raise ValueError("ecosystem.access_tiers must be a sequence")
    tier_ids = frozenset(str(t.get("id", "")) for t in tiers_raw if isinstance(t, Mapping))
    if tier_ids != EXPECTED_ACCESS_TIER_IDS:
        raise ValueError(f"ecosystem.access_tiers drifted: {sorted(tier_ids)}")

    segs_raw = ecosystem.get("segments")
    if (
        not isinstance(segs_raw, Sequence)
        or isinstance(segs_raw, str)
        or len(segs_raw) != EXPECTED_SEGMENT_COUNT
    ):
        raise ValueError(f"ecosystem.segments must define all {EXPECTED_SEGMENT_COUNT} segments")
    segment_ids = frozenset(str(s.get("id", "")) for s in segs_raw if isinstance(s, Mapping))

    mfrs_raw = ecosystem.get("manufacturers")
    if (
        not isinstance(mfrs_raw, Sequence)
        or isinstance(mfrs_raw, str)
        or len(mfrs_raw) < MIN_MANUFACTURER_COUNT
    ):
        raise ValueError(
            f"ecosystem.manufacturers must list at least {MIN_MANUFACTURER_COUNT} entries"
        )

    seen_ids: set[str] = set()
    computed_tiers: dict[str, int] = {t: 0 for t in EXPECTED_ACCESS_TIER_IDS}
    covered_catalog_dts: set[str] = set()
    for item in mfrs_raw:
        tier, dts = _validate_manufacturer_record(
            item,
            seen_ids=seen_ids,
            segment_ids=segment_ids,
            tier_ids=tier_ids,
            valid_sites=valid_sites,
            catalog=catalog,
        )
        computed_tiers[tier] += 1
        covered_catalog_dts.update(dts)

    expected_linked_dts = {dt.value for dt in links if dt not in NON_PRODUCT_CATALOG_DEVICES}
    missing_linked = sorted(expected_linked_dts - covered_catalog_dts)
    if missing_linked:
        raise ValueError(
            f"ecosystem.manufacturers omits catalogued manufacturer devices: {missing_linked}"
        )

    _validate_modality_list(
        ecosystem.get("sensing_modalities"),
        expected_kind="sensing",
        expected_count=EXPECTED_SENSING_MODALITY_COUNT,
        valid_sites=valid_sites,
    )
    _validate_modality_list(
        ecosystem.get("actuation_modalities"),
        expected_kind="actuation",
        expected_count=EXPECTED_ACTUATION_MODALITY_COUNT,
        valid_sites=valid_sites,
    )

    counts = ecosystem.get("summary_counts")
    excluded_count = computed_tiers["excluded_boundary"]
    expected_counts = {
        "total_manufacturers": len(mfrs_raw),
        "total_segments": len(segs_raw),
        "sensing_modalities": EXPECTED_SENSING_MODALITY_COUNT,
        "actuation_modalities": EXPECTED_ACTUATION_MODALITY_COUNT,
        "in_sensory_scope": len(mfrs_raw) - excluded_count,
        "excluded_boundary": excluded_count,
        "by_access_tier": computed_tiers,
    }
    if counts != expected_counts:
        raise ValueError(f"ecosystem.summary_counts drifted: {counts!r} != {expected_counts!r}")
