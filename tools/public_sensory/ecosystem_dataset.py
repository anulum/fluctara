# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Curated hardware ecosystem dataset loader and schema constants
"""Load the curated universal sensorics ecosystem JSON dataset with strict checks."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Final, NoReturn

from tools.public_sensory_content import MANUFACTURER_DISCLAIMER

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]

#: Versioned schema identifier for the descriptive ecosystem reference payload.
ECOSYSTEM_SCHEMA_VERSION: Final[str] = "fluctara.sensory-ecosystem.v1"

#: Default curated JSON dataset path for manufacturers and modalities.
DEFAULT_ECOSYSTEM_DATA_PATH: Final[Path] = (
    _REPO_ROOT / "operations/catalogue/sensory_ecosystem.json"
)

#: Default Draft 2020-12 JSON Schema path governing curated and published payloads.
DEFAULT_ECOSYSTEM_SCHEMA_PATH: Final[Path] = (
    _REPO_ROOT / "schemas/fluctara.sensory-ecosystem.v1.schema.json"
)

#: Minimum distinct manufacturers guaranteed by the universal ecosystem directory.
MIN_MANUFACTURER_COUNT: Final[int] = 122

#: Expected counts for the biophysical sensing and actuation taxonomies.
EXPECTED_SENSING_MODALITY_COUNT: Final[int] = 34
EXPECTED_ACTUATION_MODALITY_COUNT: Final[int] = 10
EXPECTED_SEGMENT_COUNT: Final[int] = 10

#: Canonical qualification-honest status tier identifiers.
EXPECTED_ACCESS_TIER_IDS: Final[frozenset[str]] = frozenset(
    {
        "works_today",
        "open_bridge",
        "planned_sdk_oauth",
        "excluded_boundary",
    }
)

#: Allowed top-level keys in the curated JSON data file and published payload.
CURATED_DATASET_KEYS: Final[frozenset[str]] = frozenset(
    {
        "schema",
        "access_tiers",
        "segments",
        "manufacturers",
        "sensing_modalities",
        "actuation_modalities",
    }
)
PUBLISHED_PAYLOAD_KEYS: Final[frozenset[str]] = CURATED_DATASET_KEYS | frozenset(
    {"disclaimer", "summary_counts"}
)

MANUFACTURER_REQUIRED_KEYS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "name",
        "region",
        "segment",
        "models",
        "modalities",
        "site_ids",
        "access_tier",
        "transports",
        "qualification_note",
        "catalog_device_types",
    }
)
MANUFACTURER_ALLOWED_KEYS: Final[frozenset[str]] = MANUFACTURER_REQUIRED_KEYS | frozenset(
    {"runtime_capability"}
)
MODALITY_KEYS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "kind",
        "biophysical_class",
        "name",
        "site_id",
        "rate_and_unit",
        "status",
        "boundary_note",
    }
)

#: Public truthfulness disclaimer attached to the ecosystem directory.
ECOSYSTEM_DISCLAIMER: Final[str] = (
    f"{MANUFACTURER_DISCLAIMER} Fluctara is not a medical device and makes no vendor endorsement, "
    "clinical validation, or hardware-qualification claim until signed bench evidence is published."
)

#: Segments restricted unconditionally to excluded_boundary (outside non-invasive sensory scope).
EXCLUDED_BOUNDARY_SEGMENTS: Final[frozenset[str]] = frozenset(
    {
        "triggers-clinical-bci",
        "investigational-neuromodulation",
    }
)

#: Modality tokens that must never appear in a supported or planned sensory integration tier.
EXCLUDED_BOUNDARY_MODALITY_TOKENS: Final[tuple[str, ...]] = (
    "TMS",
    "tDCS",
    "tACS",
    "tRNS",
    "taVNS",
    "tcVNS",
    "tFUS",
    "LIFU",
    "tPBM",
    "ECoG",
    "sEEG",
    "Intracortical",
    "OPM-MEG",
    "EIT",
)

#: Precompiled boundary regex matching any excluded-boundary modality token.
EXCLUDED_BOUNDARY_TOKEN_RE: Final[re.Pattern[str]] = re.compile(
    r"(?<![A-Za-z0-9])("
    + "|".join(re.escape(tok) for tok in EXCLUDED_BOUNDARY_MODALITY_TOKENS)
    + r")(?![A-Za-z0-9])"
)

#: Shipped browser runtime capabilities permitted to back a works_today vendor entry.
SHIPPED_RUNTIME_CAPABILITIES: Final[frozenset[str]] = frozenset(
    {
        "webhid_runtime",
        "webaudio_runtime",
    }
)

#: Vendor-free regex rejecting internal planning/seat IDs or unapproved capability-wall claims.
PROHIBITED_INTERNAL_CODE_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:T[0-8]\.\d+|ENT-RES(?:-\d+)?|GAP-\d+|OD-\d+|BODY-03|Wave\s+4[A-G])\b"
    r"|\b[a-z]+-[0-9a-f]{8}\b"
    r"|\b(?:wall[_\s-]?[12]|two-wall|enterprise_research_wall|researcher\s+enclave|"
    r"regulated\s+enclave|bids-ieeg|trigger\s+target)\b",
    re.IGNORECASE,
)


def _reject_json_constant(value: str) -> NoReturn:
    """Reject non-standard JSON numeric constants such as NaN or Infinity."""

    raise ValueError(f"ecosystem dataset contains non-JSON numeric constant: {value!r}")


def _unique_json_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Decode a JSON object while refusing duplicate member names."""

    members: dict[str, object] = {}
    for key, value in pairs:
        if key in members:
            raise ValueError(f"ecosystem dataset contains duplicate JSON key: {key!r}")
        members[key] = value
    return members


def load_ecosystem_dataset(path: Path = DEFAULT_ECOSYSTEM_DATA_PATH) -> dict[str, object]:
    """Load and structurally pre-check the curated JSON ecosystem dataset."""

    raw = path.read_text(encoding="utf-8")
    loaded: object = json.loads(
        raw,
        parse_constant=_reject_json_constant,
        object_pairs_hook=_unique_json_pairs,
    )
    if not isinstance(loaded, dict):
        raise ValueError("ecosystem dataset root must be a JSON object")
    if set(loaded.keys()) != CURATED_DATASET_KEYS:
        raise ValueError(
            f"ecosystem dataset keys drifted: {sorted(loaded.keys())} != "
            f"{sorted(CURATED_DATASET_KEYS)}"
        )
    return loaded
