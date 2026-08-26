# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Profile privacy architecture integration tests
"""Exercise the tracked profile taxonomy, live declarations, CLI, and denial controls."""

from __future__ import annotations

import copy
import importlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
from tools import profile_privacy_architecture as architecture

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = REPOSITORY_ROOT / architecture.DEFAULT_REGISTRY
SCHEMA_PATH = REPOSITORY_ROOT / "schemas/fluctara.profile-privacy-taxonomy.v1.schema.json"


def registry() -> architecture.Table:
    """Return a deep copy of the tracked production registry."""

    return copy.deepcopy(architecture.load_registry(REGISTRY_PATH))


def run_tool(*arguments: str) -> subprocess.CompletedProcess[str]:
    """Run the production CLI from the repository root."""

    return subprocess.run(
        [sys.executable, "-m", "tools.profile_privacy_architecture", *arguments],
        cwd=REPOSITORY_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )


def errors_for(value: architecture.Table) -> list[str]:
    """Return all validation findings for a registry copy."""

    errors, _ = architecture.validate_registry(value)
    return errors


def row_by_id(value: architecture.Table, group: str, identifier: str) -> architecture.Table:
    """Return one mutable registry row by identifier."""

    rows = cast(list[architecture.Table], value[group])
    return next(row for row in rows if row["id"] == identifier)


def assert_finding(value: architecture.Table, expected: str) -> None:
    """Assert that a mutated registry fails with a named finding."""

    assert any(expected in error for error in errors_for(value)), expected


def test_tracked_registry_schema_live_inventory_and_joined_report() -> None:
    """The tracked object must validate against JSON Schema and live profile declarations."""

    value = registry()
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator_type = cast(Any, importlib.import_module("jsonschema")).Draft202012Validator
    validator_type.check_schema(schema)
    validator_type(schema).validate(value)

    summary = architecture.validate(REGISTRY_PATH)
    assert summary == architecture.ValidationSummary(
        field_count=59,
        never_collect_count=18,
        category_count=16,
        policy_profile_count=5,
        legacy_field_count=26,
        dpia_decision="DPIA_REQUIRED_BEFORE_PROFILE_SERVICE",
    )
    assert value["current_inventory"] == architecture.live_current_inventory()

    report = architecture.render_report(value)
    assert report["collection_authority"] is False
    assert report["profile_service_state"] == "not_implemented"
    assert report["dpia_decision"] == "DPIA_REQUIRED_BEFORE_PROFILE_SERVICE"
    assert cast(dict[str, int], report["categories"])["auditory"] == 5
    fields = cast(list[architecture.Table], report["fields"])
    raw_binaural = next(
        field for field in fields if field["path"] == "auditory.raw_binaural_tolerance"
    )
    assert raw_binaural["purpose_id"] == "PUR-PERSONALISE"
    assert raw_binaural["grant_mode"] == "active_grant"
    assert raw_binaural["retention_profile"] == "RET-PERSONALISE"
    assert raw_binaural["sharing"] == ["fluctara_service"]
    assert "provenance" in raw_binaural
    assert "max_freshness_hours" in raw_binaural


def test_cli_validates_reports_and_executes_negative_controls(tmp_path: Path) -> None:
    """The operator CLI must validate, emit a value-free report, and prove fail-closed cases."""

    validation = run_tool("validate")
    self_test = run_tool("self-test")
    output = tmp_path / "report.json"
    report = run_tool("report", "--output", str(output))
    stdout_report = run_tool("report")

    assert validation.returncode == 0, validation.stderr
    assert "59 fields, 18 never-collect classes, 16 categories" in validation.stdout
    assert self_test.returncode == 0, self_test.stderr
    assert "8 negative controls rejected" in self_test.stdout
    assert report.returncode == 0, report.stderr
    assert stdout_report.returncode == 0, stdout_report.stderr
    assert architecture.self_test(registry()) == 8
    direct_output = tmp_path / "direct-report.json"
    assert (
        architecture.main(
            ["--registry", str(REGISTRY_PATH), "report", "--output", str(direct_output)]
        )
        == 0
    )
    assert architecture.main(["--registry", str(REGISTRY_PATH), "self-test"]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["record_id"] == "profile-privacy-field-taxonomy"
    assert payload["field_count"] == 59
    assert payload["never_collect_count"] == 18
    assert not any("subject-a" in json.dumps(field) for field in payload["fields"])


def test_registry_metadata_sources_and_vocabulary_fail_closed() -> None:
    """Authority, source custody, and controlled vocabularies must not drift."""

    for key, replacement, finding in (
        # Stale coded contract (pre-2026-08-26 record identity) must be rejected exactly.
        ("record_id", "CO1-PER-001", "unexpected record identity"),
        ("status", "approved", "collection-authorising state"),
        ("purpose_registry_version", "stale", "executable registry drift"),
        ("decision", "", "expected a non-empty string"),
        ("authority_ceiling", "none", "expected non-empty strings"),
    ):
        value = registry()
        value[key] = replacement
        assert_finding(value, finding)

    for identifier, finding in (
        ("SRC-GDPR", "missing official GDPR"),
        ("SRC-EDPB-DPIA", "missing official EDPB"),
        ("SRC-FDPIC-DPIA", "missing official Swiss FDPIC"),
    ):
        value = registry()
        cast(list[architecture.Table], value["sources"])[:] = [
            row
            for row in cast(list[architecture.Table], value["sources"])
            if row["id"] != identifier
        ]
        if identifier == "SRC-FDPIC-DPIA":
            cast(list[architecture.Table], value["sources"])[:] = [
                row
                for row in cast(list[architecture.Table], value["sources"])
                if row["id"] != "SRC-FDPIC-TRANSPARENCY"
            ]
        assert_finding(value, finding)

    value = registry()
    controlled = cast(architecture.Table, value["controlled_vocabulary"])
    cast(list[str], controlled["categories"]).pop()
    assert_finding(value, "controlled_vocabulary.categories")

    value = registry()
    controlled = cast(architecture.Table, value["controlled_vocabulary"])
    cast(list[str], controlled["states"]).append("collection_enabled")
    assert_finding(value, "controlled_vocabulary.states")


def test_policy_profiles_match_executable_purpose_and_retention_contracts() -> None:
    """Every reusable policy must match live basis, lifecycle, and recipient constraints."""

    mutations: list[tuple[str, object, str]] = [
        ("purpose_id", "PUR-UNKNOWN", "unknown executable purpose"),
        ("grant_mode", "silent", "executable purpose mismatch"),
        ("retention_profile", "RET-UNKNOWN", "executable purpose mismatch"),
        ("sharing", ["unapproved_processor"], "recipient exceeds"),
        ("implementation_gates", [], "expected non-empty strings"),
    ]
    for key, replacement, finding in mutations:
        value = registry()
        row_by_id(value, "policy_profiles", "POL-PERSONALISE")[key] = replacement
        assert_finding(value, finding)

    value = registry()
    account = row_by_id(value, "policy_profiles", "POL-ACCOUNT-METADATA")
    account["implementation_gates"] = ["owner_privacy_review"]
    assert_finding(value, "unresolved retention is not gated")

    value = registry()
    profiles = cast(list[architecture.Table], value["policy_profiles"])
    profiles.append(copy.deepcopy(profiles[0]))
    assert_finding(value, "duplicate id")


@pytest.mark.parametrize(
    ("identifier", "key", "replacement", "finding"),
    [
        ("FLD-AUD-BINAURAL", "category", "unknown", "unknown value"),
        ("FLD-AUD-BINAURAL", "path", "visual.raw_binaural_tolerance", "prefix mismatch"),
        ("FLD-AUD-BINAURAL", "state", "enabled", "unknown value"),
        ("FLD-AUD-BINAURAL", "sensitivity", "public", "unknown value"),
        ("FLD-AUD-BINAURAL", "provenance", ["guess"], "unknown value"),
        ("FLD-AUD-BINAURAL", "confidence", "certain", "unknown value"),
        ("FLD-AUD-BINAURAL", "max_freshness_hours", 0, "positive integer"),
        ("FLD-AUD-BINAURAL", "optional", "yes", "expected a boolean"),
        ("FLD-AUD-BINAURAL", "purpose", "short", "field-specific justification"),
        ("FLD-AUD-BINAURAL", "minimisation", "short", "field-specific review"),
        ("FLD-AUD-BINAURAL", "policy_profile", "POL-UNKNOWN", "unknown value"),
        ("FLD-CONTEXT-POSTURE", "state", "planned_optional", "context must be transient"),
        ("FLD-PHYS-HR", "state", "planned_optional", "physiology cannot be"),
        ("FLD-INFER-TOLERANCE", "provenance", ["self_report"], "inference requires"),
        ("FLD-IMPORT-MEASUREMENT", "state", "planned_optional", "import-only state"),
        ("FLD-CAL-IAF", "provenance", ["self_report"], "calibrated-only provenance"),
        ("FLD-AUD-BINAURAL", "optional", False, "must remain optional"),
    ],
)
def test_field_contract_rejects_semantic_drift(
    identifier: str,
    key: str,
    replacement: object,
    finding: str,
) -> None:
    """Field-purpose rows must reject shape, lifecycle, and provenance drift."""

    value = registry()
    row_by_id(value, "fields", identifier)[key] = replacement
    assert_finding(value, finding)


def test_sensitive_fields_require_explicit_grant_and_complete_category_coverage() -> None:
    """Sensitive collection cannot inherit a weaker basis or omit a field family."""

    value = registry()
    row_by_id(value, "fields", "FLD-AUD-BINAURAL")["sensitivity"] = "sensitive_health"
    assert_finding(value, "sensitive field lacks active explicit grant")

    value = registry()
    fields = cast(list[architecture.Table], value["fields"])
    fields[:] = [row for row in fields if row["category"] != "anthropometry"]
    assert_finding(value, "category coverage")

    value = registry()
    fields = cast(list[architecture.Table], value["fields"])
    fields[1]["path"] = fields[0]["path"]
    assert_finding(value, "duplicate path")


def test_never_collect_and_legacy_dispositions_cover_current_state() -> None:
    """Prohibited classes and every current field must have non-overlapping dispositions."""

    value = registry()
    never_rows = cast(list[architecture.Table], value["never_collect"])
    never_rows[0]["path"] = cast(list[architecture.Table], value["fields"])[0]["path"]
    assert_finding(value, "also allowlisted")

    value = registry()
    never_rows = cast(list[architecture.Table], value["never_collect"])
    never_rows[:] = [row for row in never_rows if row["category"] != "thermal"]
    assert_finding(value, "every taxonomy category")

    value = registry()
    row_by_id(value, "never_collect", "NEVER-EXACT-BIRTH")["legacy_fields"] = ["unknown"]
    assert_finding(value, "unknown current fields")

    value = registry()
    inventory = cast(dict[str, list[str]], value["current_inventory"])
    inventory["Profile"] = inventory["Profile"][:-1]
    assert_finding(value, "live declaration drift")

    value = registry()
    dispositions = cast(list[architecture.Table], value["current_field_dispositions"])
    dispositions[0]["fields"] = ["id"]
    assert_finding(value, "current_field_dispositions: expected")

    value = registry()
    dispositions = cast(list[architecture.Table], value["current_field_dispositions"])
    cast(list[str], dispositions[1]["fields"]).append("id")
    assert_finding(value, "duplicate disposition")

    value = registry()
    dispositions = cast(list[architecture.Table], value["current_field_dispositions"])
    dispositions[0]["successors"] = ["missing.path"]
    assert_finding(value, "unknown paths")

    value = registry()
    retire = next(
        row
        for row in cast(list[architecture.Table], value["current_field_dispositions"])
        if row["decision"] == "retire"
    )
    retire["successors"] = ["administration.age_band"]
    assert_finding(value, "retiring decisions cannot name successors")


def test_dpia_preassessment_is_mandatory_and_report_rejects_invalid_input() -> None:
    """High-risk processing must remain blocked behind formal review and residual gates."""

    value = registry()
    preassessment = cast(architecture.Table, value["high_risk_preassessment"])
    preassessment["decision"] = "NOT_REQUIRED"
    assert_finding(value, "must require a DPIA")
    with pytest.raises(architecture.ArchitectureError, match="must require a DPIA"):
        architecture.render_report(value)
    with pytest.raises(architecture.ArchitectureError, match="must require a DPIA"):
        architecture.materialise_fields(value)

    value = registry()
    preassessment = cast(architecture.Table, value["high_risk_preassessment"])
    preassessment["residual_gates"] = ["privacy review"]
    assert_finding(value, "formal owner approval missing")

    value = registry()
    preassessment = cast(architecture.Table, value["high_risk_preassessment"])
    risks = cast(list[architecture.Table], preassessment["principal_risks"])
    risks.append(copy.deepcopy(risks[0]))
    assert_finding(value, "duplicate id")


def test_loader_and_cli_reject_non_objects_malformed_json_and_missing_files(
    tmp_path: Path,
) -> None:
    """Invalid registry files must fail without a report or partial success."""

    not_object = tmp_path / "array.json"
    not_object.write_text("[]\n", encoding="utf-8")
    with pytest.raises(architecture.ArchitectureError, match="expected a JSON object"):
        architecture.load_registry(not_object)

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{", encoding="utf-8")
    malformed_result = run_tool("--registry", str(malformed), "validate")
    missing_result = run_tool("--registry", str(tmp_path / "missing.json"), "validate")
    assert malformed_result.returncode == 1
    assert missing_result.returncode == 1

    assert architecture.main(["--registry", str(REGISTRY_PATH), "validate"]) == 0
    assert architecture.main(["--registry", str(malformed), "validate"]) == 1


def test_low_level_shape_failures_are_reported_without_crashing() -> None:
    """Malformed arrays and required strings must produce contextual findings."""

    value = registry()
    value["fields"] = ["not-an-object"]
    findings = errors_for(value)
    assert "fields[0]: expected an object" in findings
    assert any("category coverage" in finding for finding in findings)

    value = registry()
    value["controlled_vocabulary"] = "bad"
    findings = errors_for(value)
    assert "controlled_vocabulary: expected an object" in findings

    value = registry()
    value["high_risk_preassessment"] = "bad"
    findings = errors_for(value)
    assert "high_risk_preassessment: expected an object" in findings
