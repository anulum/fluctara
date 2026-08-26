# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile privacy architecture validator
"""Validate the review-stage profile DPIA, purpose map, and field taxonomy."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from fluctara.api.v1.personalization import PersonalizeRequest, ProfileUpdate
from fluctara.db.models import Profile
from fluctara.personalization.profile_builder import UserProfile
from fluctara.privacy.registry import (
    PURPOSE_REGISTRY_VERSION,
    PURPOSES,
    RETENTION_PROFILES,
)

DEFAULT_REGISTRY = Path("privacy/profile_field_taxonomy_v1.json")
REGISTRY_SCHEMA = "fluctara.profile-privacy-taxonomy.v1"
REQUIRED_CATEGORIES = {
    "administration",
    "anthropometry",
    "anatomy",
    "auditory",
    "visual",
    "tactile",
    "vestibular",
    "thermal",
    "physiology",
    "rhythm",
    "accessibility",
    "preference",
    "context",
    "inferred",
    "imported",
    "calibrated",
}
REQUIRED_STATES = {
    "planned_optional",
    "current_minimised",
    "transient_only",
    "derived_only",
    "import_only",
    "calibrated_only",
}
REQUIRED_SENSITIVITIES = {
    "ordinary",
    "private",
    "sensitive_health",
    "special_category",
}
REQUIRED_PROVENANCE = {
    "system",
    "self_report",
    "session_request",
    "calibration",
    "device_import",
    "platform_import",
    "derived",
}
REQUIRED_CONFIDENCE = {
    "not_applicable",
    "declared",
    "measured_with_quality",
    "derived_with_uncertainty",
}
SENSITIVE = {"sensitive_health", "special_category"}

Table = dict[str, object]


class ArchitectureError(ValueError):
    """Raised when the profile privacy architecture fails closed."""


@dataclass(frozen=True)
class ValidationSummary:
    """Counts and gate state for a validated architecture.

    Attributes
    ----------
    field_count:
        Number of allowlisted review-stage fields.
    never_collect_count:
        Number of explicitly prohibited field classes.
    category_count:
        Number of represented taxonomy categories.
    policy_profile_count:
        Number of reusable purpose and lifecycle profiles.
    legacy_field_count:
        Number of distinct current implementation fields with dispositions.
    dpia_decision:
        High-risk pre-assessment decision.
    """

    field_count: int
    never_collect_count: int
    category_count: int
    policy_profile_count: int
    legacy_field_count: int
    dpia_decision: str


def load_registry(path: Path = DEFAULT_REGISTRY) -> Table:
    """Load a JSON profile privacy registry.

    Parameters
    ----------
    path:
        Registry path.

    Returns
    -------
    dict[str, object]
        Parsed top-level mapping.

    Raises
    ------
    ArchitectureError
        If the file is not a JSON object.
    """

    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ArchitectureError("registry: expected a JSON object")
    return cast(Table, value)


def _table_array(data: Table, key: str, errors: list[str]) -> list[Table]:
    value = data.get(key)
    if not isinstance(value, list):
        errors.append(f"{key}: expected an array")
        return []
    rows: list[Table] = []
    for index, item in enumerate(value):
        if isinstance(item, dict):
            rows.append(cast(Table, item))
        else:
            errors.append(f"{key}[{index}]: expected an object")
    return rows


def _required_string(row: Table, key: str, context: str, errors: list[str]) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{context}.{key}: expected a non-empty string")
        return ""
    return value


def _string_array(
    row: Table,
    key: str,
    context: str,
    errors: list[str],
    *,
    allow_empty: bool = False,
) -> list[str]:
    value = row.get(key)
    if (
        not isinstance(value, list)
        or (not value and not allow_empty)
        or not all(isinstance(item, str) and item for item in value)
    ):
        errors.append(f"{context}.{key}: expected non-empty strings")
        return []
    values = cast(list[str], value)
    if len(values) != len(set(values)):
        errors.append(f"{context}.{key}: duplicate value")
    return values


def _unique(rows: list[Table], key: str, group: str, errors: list[str]) -> set[str]:
    values = [
        _required_string(row, key, f"{group}[{index}]", errors) for index, row in enumerate(rows)
    ]
    present = [value for value in values if value]
    if len(present) != len(set(present)):
        errors.append(f"{group}: duplicate {key}")
    return set(present)


def live_current_inventory() -> dict[str, list[str]]:
    """Return current profile-related fields from production declarations.

    Returns
    -------
    dict[str, list[str]]
        Sorted field names for ORM, API, and compiler-input surfaces.
    """

    return {
        "Profile": sorted(column.name for column in Profile.__table__.columns),
        "PersonalizeRequest": sorted(PersonalizeRequest.model_fields),
        "ProfileUpdate": sorted(ProfileUpdate.model_fields),
        "UserProfile": sorted(UserProfile.__dataclass_fields__),
    }


def _controlled_values(
    registry: Table,
    errors: list[str],
) -> tuple[set[str], set[str], set[str], set[str], set[str]]:
    value = registry.get("controlled_vocabulary")
    if not isinstance(value, dict):
        errors.append("controlled_vocabulary: expected an object")
        return set(), set(), set(), set(), set()
    controlled = cast(Table, value)
    groups = []
    for key, expected in (
        ("categories", REQUIRED_CATEGORIES),
        ("states", REQUIRED_STATES),
        ("sensitivities", REQUIRED_SENSITIVITIES),
        ("provenance", REQUIRED_PROVENANCE),
        ("confidence", REQUIRED_CONFIDENCE),
    ):
        actual = set(_string_array(controlled, key, "controlled_vocabulary", errors))
        if actual != expected:
            errors.append(
                f"controlled_vocabulary.{key}: expected {sorted(expected)}, got {sorted(actual)}"
            )
        groups.append(actual)
    return cast(tuple[set[str], set[str], set[str], set[str], set[str]], tuple(groups))


def _validate_profiles(
    registry: Table,
    errors: list[str],
) -> tuple[list[Table], dict[str, Table]]:
    profiles = _table_array(registry, "policy_profiles", errors)
    profile_ids = _unique(profiles, "id", "policy_profiles", errors)
    by_id = {
        cast(str, row["id"]): row
        for row in profiles
        if isinstance(row.get("id"), str) and cast(str, row["id"]) in profile_ids
    }
    for index, row in enumerate(profiles):
        context = f"policy_profiles[{index}]"
        purpose_id = _required_string(row, "purpose_id", context, errors)
        grant_mode = _required_string(row, "grant_mode", context, errors)
        retention_id = _required_string(row, "retention_profile", context, errors)
        _required_string(row, "storage_limit", context, errors)
        _required_string(row, "export", context, errors)
        _required_string(row, "deletion", context, errors)
        sharing = _string_array(row, "sharing", context, errors)
        gates = _string_array(row, "implementation_gates", context, errors)
        purpose = PURPOSES.get(purpose_id)
        if purpose is None:
            errors.append(f"{context}.purpose_id: unknown executable purpose")
            continue
        if grant_mode != purpose.grant_mode:
            errors.append(f"{context}.grant_mode: executable purpose mismatch")
        retention = RETENTION_PROFILES.get(retention_id)
        if retention_id != purpose.retention_profile or retention is None:
            errors.append(f"{context}.retention_profile: executable purpose mismatch")
        if not set(sharing) <= set(purpose.recipients):
            errors.append(f"{context}.sharing: recipient exceeds executable purpose")
        if (
            retention is not None
            and not retention.approved
            and not any("retention" in gate for gate in gates)
        ):
            errors.append(f"{context}.implementation_gates: unresolved retention is not gated")
    return profiles, by_id


def _validate_fields(
    registry: Table,
    profile_by_id: dict[str, Table],
    vocabulary: tuple[set[str], set[str], set[str], set[str], set[str]],
    errors: list[str],
) -> tuple[list[Table], set[str]]:
    categories, states, sensitivities, provenance_values, confidence_values = vocabulary
    fields = _table_array(registry, "fields", errors)
    _unique(fields, "id", "fields", errors)
    paths = _unique(fields, "path", "fields", errors)
    represented: set[str] = set()

    for index, row in enumerate(fields):
        context = f"fields[{index}]"
        path = _required_string(row, "path", context, errors)
        category = _required_string(row, "category", context, errors)
        state = _required_string(row, "state", context, errors)
        profile_id = _required_string(row, "policy_profile", context, errors)
        sensitivity = _required_string(row, "sensitivity", context, errors)
        confidence = _required_string(row, "confidence", context, errors)
        provenance = set(_string_array(row, "provenance", context, errors))
        purpose = _required_string(row, "purpose", context, errors)
        minimisation = _required_string(row, "minimisation", context, errors)
        _required_string(row, "value_shape", context, errors)
        freshness = row.get("max_freshness_hours")
        optional = row.get("optional")

        if category not in categories:
            errors.append(f"{context}.category: unknown value")
        else:
            represented.add(category)
        if path and path.partition(".")[0] != category:
            errors.append(f"{context}.path: category prefix mismatch")
        if state not in states:
            errors.append(f"{context}.state: unknown value")
        if sensitivity not in sensitivities:
            errors.append(f"{context}.sensitivity: unknown value")
        if not provenance <= provenance_values:
            errors.append(f"{context}.provenance: unknown value")
        if confidence not in confidence_values:
            errors.append(f"{context}.confidence: unknown value")
        if not isinstance(freshness, int) or isinstance(freshness, bool) or freshness < 1:
            errors.append(f"{context}.max_freshness_hours: expected a positive integer")
        if not isinstance(optional, bool):
            errors.append(f"{context}.optional: expected a boolean")
        if len(purpose) < 20:
            errors.append(f"{context}.purpose: expected a field-specific justification")
        if len(minimisation) < 20:
            errors.append(f"{context}.minimisation: expected a field-specific review")

        profile = profile_by_id.get(profile_id)
        if profile is None:
            errors.append(f"{context}.policy_profile: unknown value")
            continue
        grant_mode = profile.get("grant_mode")
        if sensitivity in SENSITIVE and grant_mode != "active_explicit_grant":
            errors.append(f"{context}: sensitive field lacks active explicit grant")
        if category == "context" and (
            state != "transient_only" or not isinstance(freshness, int) or freshness > 24
        ):
            errors.append(f"{context}: context must be transient and expire within 24 hours")
        if category == "physiology" and state != "transient_only":
            errors.append(f"{context}: physiology cannot be a durable profile field")
        if category == "inferred" and (
            state != "derived_only"
            or provenance != {"derived"}
            or confidence != "derived_with_uncertainty"
        ):
            errors.append(f"{context}: inference requires derivation and explicit uncertainty")
        if category == "imported" and state != "import_only":
            errors.append(f"{context}: imported field requires import-only state")
        if category == "calibrated" and (
            state != "calibrated_only" or "calibration" not in provenance
        ):
            errors.append(f"{context}: calibration field lacks calibrated-only provenance")
        if optional is False and category != "administration":
            errors.append(f"{context}: non-administration field must remain optional")

    if represented != REQUIRED_CATEGORIES:
        errors.append(
            f"fields: category coverage expected {sorted(REQUIRED_CATEGORIES)}, "
            f"got {sorted(represented)}"
        )
    return fields, paths


def _validate_never_collect(
    registry: Table,
    field_paths: set[str],
    current_names: set[str],
    errors: list[str],
) -> list[Table]:
    rows = _table_array(registry, "never_collect", errors)
    _unique(rows, "id", "never_collect", errors)
    paths = _unique(rows, "path", "never_collect", errors)
    if paths & field_paths:
        errors.append(f"never_collect: paths also allowlisted: {sorted(paths & field_paths)}")
    represented: set[str] = set()
    for index, row in enumerate(rows):
        context = f"never_collect[{index}]"
        category = _required_string(row, "category", context, errors)
        rationale = _required_string(row, "rationale", context, errors)
        legacy = _string_array(row, "legacy_fields", context, errors, allow_empty=True)
        represented.add(category)
        if category not in REQUIRED_CATEGORIES:
            errors.append(f"{context}.category: unknown value")
        if len(rationale) < 20:
            errors.append(f"{context}.rationale: expected a minimisation decision")
        unknown = set(legacy) - current_names
        if unknown:
            errors.append(f"{context}.legacy_fields: unknown current fields {sorted(unknown)}")
    if represented != REQUIRED_CATEGORIES:
        errors.append("never_collect: every taxonomy category requires an explicit boundary")
    return rows


def _validate_inventory_and_dispositions(
    registry: Table,
    field_paths: set[str],
    errors: list[str],
) -> int:
    live = live_current_inventory()
    value = registry.get("current_inventory")
    if not isinstance(value, dict):
        errors.append("current_inventory: expected an object")
        recorded: dict[str, object] = {}
    else:
        recorded = cast(dict[str, object], value)
    for surface, actual in live.items():
        expected = recorded.get(surface)
        if expected != actual:
            errors.append(f"current_inventory.{surface}: live declaration drift")

    current_names = {field for values in live.values() for field in values}
    dispositions = _table_array(registry, "current_field_dispositions", errors)
    covered: set[str] = set()
    for index, row in enumerate(dispositions):
        context = f"current_field_dispositions[{index}]"
        fields = set(_string_array(row, "fields", context, errors))
        successors = set(_string_array(row, "successors", context, errors, allow_empty=True))
        decision = _required_string(row, "decision", context, errors)
        reason = _required_string(row, "reason", context, errors)
        overlap = covered & fields
        if overlap:
            errors.append(f"{context}.fields: duplicate disposition {sorted(overlap)}")
        covered.update(fields)
        if len(reason) < 20:
            errors.append(f"{context}.reason: expected a minimisation decision")
        unknown_successors = successors - field_paths
        if unknown_successors:
            errors.append(f"{context}.successors: unknown paths {sorted(unknown_successors)}")
        if decision in {"retire", "move_outside_profile"} and successors:
            errors.append(f"{context}.successors: retiring decisions cannot name successors")
    if covered != current_names:
        errors.append(
            f"current_field_dispositions: expected {sorted(current_names)}, got {sorted(covered)}"
        )
    return len(current_names)


def validate_registry(registry: Table) -> tuple[list[str], ValidationSummary]:
    """Validate purpose, minimisation, drift, and DPIA gates.

    Parameters
    ----------
    registry:
        Parsed architecture registry.

    Returns
    -------
    tuple[list[str], ValidationSummary]
        Findings and deterministic counts. Counts describe parsed rows even
        when findings exist.
    """

    errors: list[str] = []
    if registry.get("schema_version") != REGISTRY_SCHEMA:
        errors.append("registry.schema_version: unsupported value")
    if registry.get("record_id") != "profile-privacy-field-taxonomy":
        errors.append("registry.record_id: unexpected record identity")
    if registry.get("status") != "review_candidate_not_collection_authority":
        errors.append("registry.status: collection-authorising state is forbidden")
    if registry.get("default_decision") != "deny":
        errors.append("registry.default_decision: must fail closed")
    if registry.get("current_collection_authority") is not False:
        errors.append("registry.current_collection_authority: must remain false")
    if registry.get("profile_service_state") != "not_implemented":
        errors.append("registry.profile_service_state: dependent service is not authorised")
    if registry.get("purpose_registry_version") != PURPOSE_REGISTRY_VERSION:
        errors.append("registry.purpose_registry_version: executable registry drift")
    _required_string(registry, "decision", "registry", errors)
    _string_array(registry, "authority_ceiling", "registry", errors)

    sources = _table_array(registry, "sources", errors)
    source_ids = _unique(sources, "id", "sources", errors)
    del source_ids
    official_hosts = {
        cast(str, row.get("locator", ""))
        for row in sources
        if row.get("kind") in {"official_law", "official_guidance"}
    }
    if not any("eur-lex.europa.eu" in locator for locator in official_hosts):
        errors.append("sources: missing official GDPR source")
    if not any("edpb.europa.eu" in locator for locator in official_hosts):
        errors.append("sources: missing official EDPB source")
    if not any("edoeb.admin.ch" in locator for locator in official_hosts):
        errors.append("sources: missing official Swiss FDPIC source")

    vocabulary = _controlled_values(registry, errors)
    profiles, profile_by_id = _validate_profiles(registry, errors)
    fields, field_paths = _validate_fields(registry, profile_by_id, vocabulary, errors)
    live_names = {field for values in live_current_inventory().values() for field in values}
    never_collect = _validate_never_collect(registry, field_paths, live_names, errors)
    legacy_count = _validate_inventory_and_dispositions(registry, field_paths, errors)

    preassessment_value = registry.get("high_risk_preassessment")
    if not isinstance(preassessment_value, dict):
        errors.append("high_risk_preassessment: expected an object")
        preassessment: Table = {}
    else:
        preassessment = cast(Table, preassessment_value)
    decision = _required_string(preassessment, "decision", "high_risk_preassessment", errors)
    if decision != "DPIA_REQUIRED_BEFORE_PROFILE_SERVICE":
        errors.append("high_risk_preassessment.decision: must require a DPIA")
    _string_array(preassessment, "triggers", "high_risk_preassessment", errors)
    risks = _table_array(preassessment, "principal_risks", errors)
    _unique(risks, "id", "principal_risks", errors)
    gates = _string_array(preassessment, "residual_gates", "high_risk_preassessment", errors)
    if not any("formal owner approval" in gate for gate in gates):
        errors.append("high_risk_preassessment.residual_gates: formal owner approval missing")

    summary = ValidationSummary(
        field_count=len(fields),
        never_collect_count=len(never_collect),
        category_count=len({row.get("category") for row in fields}),
        policy_profile_count=len(profiles),
        legacy_field_count=legacy_count,
        dpia_decision=decision,
    )
    return errors, summary


def validate(path: Path = DEFAULT_REGISTRY) -> ValidationSummary:
    """Load and validate one registry, raising on any finding.

    Parameters
    ----------
    path:
        Registry path.

    Returns
    -------
    ValidationSummary
        Validated architecture counts.

    Raises
    ------
    ArchitectureError
        If any contract, inventory, minimisation, or DPIA gate fails.
    """

    errors, summary = validate_registry(load_registry(path))
    if errors:
        raise ArchitectureError("\n".join(errors))
    return summary


def materialise_fields(registry: Table) -> list[Table]:
    """Join each allowlisted field to its purpose and lifecycle profile.

    Parameters
    ----------
    registry:
        Validated registry.

    Returns
    -------
    list[dict[str, object]]
        Field rows with explicit basis, retention, sharing, export, deletion,
        and implementation gates.
    """

    errors, _ = validate_registry(registry)
    if errors:
        raise ArchitectureError("\n".join(errors))
    profiles = {cast(str, row["id"]): row for row in _table_array(registry, "policy_profiles", [])}
    result: list[Table] = []
    for field in _table_array(registry, "fields", []):
        profile_id = cast(str, field["policy_profile"])
        profile = profiles[profile_id]
        joined = copy.deepcopy(field)
        joined["purpose_id"] = profile["purpose_id"]
        joined["grant_mode"] = profile["grant_mode"]
        joined["retention_profile"] = profile["retention_profile"]
        joined["storage_limit"] = profile["storage_limit"]
        joined["sharing"] = profile["sharing"]
        joined["export"] = profile["export"]
        joined["deletion"] = profile["deletion"]
        joined["implementation_gates"] = profile["implementation_gates"]
        result.append(joined)
    return result


def render_report(registry: Table) -> Table:
    """Render a deterministic review report without personal values.

    Parameters
    ----------
    registry:
        Validated registry.

    Returns
    -------
    dict[str, object]
        Counts, category distribution, DPIA decision, residual gates, and
        materialised field contracts.
    """

    errors, summary = validate_registry(registry)
    if errors:
        raise ArchitectureError("\n".join(errors))
    fields = materialise_fields(registry)
    categories = {
        category: sum(row["category"] == category for row in fields)
        for category in sorted(REQUIRED_CATEGORIES)
    }
    preassessment = cast(Table, registry["high_risk_preassessment"])
    return {
        "schema_version": REGISTRY_SCHEMA,
        "record_id": "profile-privacy-field-taxonomy",
        "status": registry["status"],
        "collection_authority": False,
        "profile_service_state": registry["profile_service_state"],
        "field_count": summary.field_count,
        "never_collect_count": summary.never_collect_count,
        "legacy_field_count": summary.legacy_field_count,
        "categories": categories,
        "dpia_decision": summary.dpia_decision,
        "residual_gates": preassessment["residual_gates"],
        "fields": fields,
    }


def self_test(registry: Table) -> int:
    """Exercise fail-closed negative controls against registry copies.

    Parameters
    ----------
    registry:
        Valid production registry.

    Returns
    -------
    int
        Number of rejected negative controls.
    """

    cases: list[tuple[str, Table]] = []
    for key, value, finding in (
        ("schema_version", "unknown", "unsupported value"),
        ("default_decision", "allow", "must fail closed"),
        ("current_collection_authority", True, "must remain false"),
        ("profile_service_state", "implemented", "not authorised"),
    ):
        changed = copy.deepcopy(registry)
        changed[key] = value
        cases.append((finding, changed))

    missing_category = copy.deepcopy(registry)
    cast(list[Table], missing_category["fields"])[:] = [
        row
        for row in cast(list[Table], missing_category["fields"])
        if row.get("category") != "thermal"
    ]
    cases.append(("category coverage", missing_category))

    sensitive_basis = copy.deepcopy(registry)
    profiles = cast(list[Table], sensitive_basis["policy_profiles"])
    next(row for row in profiles if row["id"] == "POL-BIOMETRIC-SESSION")["grant_mode"] = (
        "active_grant"
    )
    cases.append(("executable purpose mismatch", sensitive_basis))

    context_retention = copy.deepcopy(registry)
    context_field = next(
        row
        for row in cast(list[Table], context_retention["fields"])
        if row["category"] == "context"
    )
    context_field["max_freshness_hours"] = 48
    cases.append(("expire within 24 hours", context_retention))

    path_collision = copy.deepcopy(registry)
    cast(list[Table], path_collision["never_collect"])[0]["path"] = cast(
        list[Table], path_collision["fields"]
    )[0]["path"]
    cases.append(("also allowlisted", path_collision))

    rejected = 0
    for finding, changed in cases:
        errors, _ = validate_registry(changed)
        if not any(finding in error for error in errors):
            raise ArchitectureError(f"negative control did not fail: {finding}")
        rejected += 1
    return rejected


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("validate", help="Validate the architecture")
    report = subparsers.add_parser("report", help="Render the joined review report")
    report.add_argument("--output", type=Path)
    subparsers.add_parser("self-test", help="Run embedded negative controls")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the profile privacy architecture command-line interface.

    Parameters
    ----------
    argv:
        Optional argument vector.

    Returns
    -------
    int
        Zero on success and one on a validation failure.
    """

    args = _parser().parse_args(argv)
    try:
        registry = load_registry(args.registry)
        if args.command == "validate":
            summary = validate(args.registry)
            print(
                f"valid: {summary.field_count} fields, "
                f"{summary.never_collect_count} never-collect classes, "
                f"{summary.category_count} categories; {summary.dpia_decision}"
            )
        elif args.command == "report":
            payload = json.dumps(render_report(registry), indent=2, sort_keys=True) + "\n"
            if args.output is None:
                print(payload, end="")
            else:
                args.output.write_text(payload, encoding="utf-8")
        else:
            print(f"self-test: {self_test(registry)} negative controls rejected")
    except (ArchitectureError, json.JSONDecodeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
