# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile policy
"""Runtime projection of the reviewed Body and Sensory Profile taxonomy."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any, cast

from fluctara.privacy.registry import PURPOSES, notice_version_for
from fluctara.refusals import RequestRefusal

PROFILE_SCHEMA_VERSION = "fluctara.body-sensory-profile.v1"
_EXECUTABLE_POLICIES = frozenset({"POL-PERSONALISE"})
_ENUM_VALUES: dict[str, frozenset[object]] = {
    "FLD-ADMIN-AGE-BAND": frozenset({"18-24", "25-34", "35-44", "45-54", "55-64", "65-plus"}),
    "FLD-AUD-BINAURAL": frozenset({"unknown", "avoid", "low", "medium", "high"}),
    "FLD-VIS-MOTION": frozenset({"system", "reduce", "standard"}),
    "FLD-VIS-CONTRAST": frozenset({"system", "standard", "high", "low"}),
    "FLD-TACTILE-ENABLED": frozenset({"enabled", "disabled"}),
    "FLD-THERMAL-ENABLED": frozenset({"enabled", "disabled"}),
    "FLD-THERMAL-DIRECTION": frozenset({"none", "warming", "cooling", "neutral"}),
    "FLD-ACCESS-SCREEN": frozenset({"system", "enabled", "disabled"}),
    "FLD-ACCESS-KEYBOARD": frozenset({"enabled", "disabled"}),
    "FLD-ACCESS-CAPTIONS": frozenset({"always", "when_available", "off"}),
    "FLD-ACCESS-TOUCH": frozenset({"standard", "enlarged"}),
    "FLD-ACCESS-ALTERNATIVE": frozenset(
        {"none", "visual", "tactile", "text", "audio", "bone_conduction", "monaural", "gentle"}
    ),
    "FLD-PREF-INTENSITY": frozenset({"conservative", "standard", "custom-bounded"}),
    "FLD-PREF-EXPERIENCE": frozenset({"new", "familiar", "experienced"}),
}


@dataclass(frozen=True)
class ProfileFieldPolicy:
    """Executable collection and freshness rules for one reviewed field."""

    id: str
    path: str
    policy_profile: str
    purpose_id: str
    provenances: frozenset[str]
    confidences: frozenset[str]
    max_freshness_hours: int
    optional: bool
    category: str
    explanation: str
    minimisation: str
    allowed_values: tuple[str, ...]


def _taxonomy() -> dict[str, Any]:
    resource = files("fluctara.profiles").joinpath("profile_field_taxonomy_v1.json")
    try:
        payload = resource.read_text(encoding="utf-8")
    except FileNotFoundError:
        payload = (Path(__file__).resolve().parents[3] / "privacy" / resource.name).read_text(
            encoding="utf-8"
        )
    return cast(dict[str, Any], json.loads(payload))


@lru_cache(maxsize=1)
def field_policies() -> dict[str, ProfileFieldPolicy]:
    """Return all reviewed fields joined to their executable purpose profile."""
    taxonomy = _taxonomy()
    profiles = {
        str(row["id"]): row for row in cast(list[dict[str, Any]], taxonomy["policy_profiles"])
    }
    result: dict[str, ProfileFieldPolicy] = {}
    for row in cast(list[dict[str, Any]], taxonomy["fields"]):
        profile_id = str(row["policy_profile"])
        profile = profiles[profile_id]
        purpose_id = str(profile["purpose_id"])
        if purpose_id not in PURPOSES:
            raise RuntimeError(f"profile taxonomy references unknown purpose {purpose_id}")
        field_id = str(row["id"])
        result[field_id] = ProfileFieldPolicy(
            id=field_id,
            path=str(row["path"]),
            policy_profile=profile_id,
            purpose_id=purpose_id,
            provenances=frozenset(map(str, cast(list[object], row["provenance"]))),
            confidences=frozenset({str(row["confidence"])}),
            max_freshness_hours=int(row["max_freshness_hours"]),
            optional=bool(row["optional"]),
            category=str(row["category"]),
            explanation=str(row["purpose"]),
            minimisation=str(row["minimisation"]),
            allowed_values=tuple(sorted(map(str, _ENUM_VALUES.get(field_id, ())))),
        )
    return result


def executable_field(field_id: str, purpose_id: str) -> ProfileFieldPolicy:
    """Resolve one field or reject absent authority and purpose mismatch."""
    policy = field_policies().get(field_id)
    if policy is None:
        raise RequestRefusal("unknown profile field")
    if policy.policy_profile not in _EXECUTABLE_POLICIES:
        raise RequestRefusal("profile field has unresolved implementation gates")
    if policy.id not in _ENUM_VALUES:
        raise RequestRefusal("profile field has no executable value allowlist")
    if policy.purpose_id != purpose_id:
        raise RequestRefusal("profile field does not belong to the requested purpose")
    return policy


def field_available(policy: ProfileFieldPolicy) -> bool:
    """Return whether policy, purpose, and value-shape gates are executable."""
    return policy.policy_profile in _EXECUTABLE_POLICIES and policy.id in _ENUM_VALUES


def validate_field_value(field_id: str, value: object) -> None:
    """Reject values outside the field's explicit minimised allowlist."""
    allowed = _ENUM_VALUES.get(field_id)
    if allowed is None or not isinstance(value, str) or value not in allowed:
        raise RequestRefusal("profile field value is outside its executable allowlist")


def validate_registry_versions(schema_version: str, notice_version: str, purpose_id: str) -> None:
    """Reject a revision written against a stale schema or a stale notice of its purpose.

    Parameters
    ----------
    schema_version : str
        The profile schema the client was built for.
    notice_version : str
        The notice version the revision carries.
    purpose_id : str
        The purpose the revision is stored under; its own notice version is the current one.

    Raises
    ------
    RequestRefusal
        If either version is not the current one.
    """
    if schema_version != PROFILE_SCHEMA_VERSION:
        raise RequestRefusal("profile schema version is stale")
    if notice_version != notice_version_for(purpose_id):
        raise RequestRefusal("privacy notice version is stale")
