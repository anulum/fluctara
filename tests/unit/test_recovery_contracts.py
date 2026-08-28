# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery Contract Tests
"""Closed-plan, manifest-path, report-verdict, and digest tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.contracts.recovery import (
    BundleEntry,
    BundleFileKind,
    CheckState,
    CommerceContinuityCanary,
    ConfigReference,
    ContinuityPreparation,
    ContinuityStep,
    DeletionGuard,
    FilesystemResourceSource,
    PostgreSQLDatabaseSource,
    RecoveryCheck,
    RecoveryPlan,
    RecoveryReport,
    ResourceClass,
    SQLiteDatabaseSource,
    recovery_digest,
)

NOW = datetime(2026, 8, 27, 21, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


def _resources(tmp_path: Path) -> tuple[FilesystemResourceSource, ...]:
    return tuple(
        FilesystemResourceSource(
            kind="filesystem",
            role=f"resource-{resource_class.value.replace('_', '-')}",
            resource_class=resource_class,
            source_path=str(tmp_path / resource_class.value),
        )
        for resource_class in ResourceClass
    )


def _plan(tmp_path: Path) -> RecoveryPlan:
    return RecoveryPlan(
        schema_version="fluctara.recovery-plan.v1",
        plan_id="nightly-provider-exit",
        recovery_point_at=NOW,
        maximum_rpo_seconds=3600,
        maximum_rto_seconds=600,
        primary_key_env="FLUCTARA_PRIMARY_DATA_KEY",
        recovery_key_env="FLUCTARA_OFFLINE_RECOVERY_KEY",
        databases=(
            SQLiteDatabaseSource(
                kind="sqlite_online",
                role="commerce",
                source_path=str(tmp_path / "commerce.db"),
            ),
        ),
        resources=_resources(tmp_path),
        config_references=(
            ConfigReference(environment_name="FLUCTARA_DB_URL", purpose="database-runtime"),
        ),
        commerce_canary=CommerceContinuityCanary(
            database_role="commerce",
            asset_resource_role="resource-object-masters",
            merchant_id="merchant-main",
            subject_user_id="alice",
            entitlement_id="entitlement-one",
            asset_id="asset-one",
        ),
        deletion_guard=DeletionGuard(database_role="commerce"),
        continuity_steps=(
            ContinuityStep(stage="incident-open", audience="operators", channel_reference="ops"),
            ContinuityStep(stage="service-recovery", audience="customers", channel_reference="web"),
            ContinuityStep(
                stage="incident-close", audience="reviewers", channel_reference="ledger"
            ),
        ),
    )


def test_plan_digest_is_canonical_and_timestamp_is_utc(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    assert plan.recovery_point_at == NOW
    assert recovery_digest(plan) == recovery_digest(plan.model_copy())
    assert len(recovery_digest(plan)) == 64


def test_draft_2020_12_schema_accepts_plan_and_rejects_secret_value(tmp_path: Path) -> None:
    schema = json.loads((ROOT / "schemas/fluctara.recovery.v1.schema.json").read_text())
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    plan = _plan(tmp_path).model_dump(mode="json")
    validator.validate(plan)
    plan["recovery_key_env"] = "embedded-secret-value"
    assert list(validator.iter_errors(plan))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("primary_key_env", "secret-value", "pattern"),
        ("recovery_key_env", "RECOVERY=secret", "pattern"),
        ("recovery_point_at", datetime(2026, 8, 27), "UTC offset"),
    ],
)
def test_plan_rejects_embedded_keys_and_naive_time(
    tmp_path: Path,
    field: str,
    value: object,
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        _plan(tmp_path).model_copy(update={field: value}).__class__.model_validate(
            {**_plan(tmp_path).model_dump(), field: value}
        )


def test_plan_requires_distinct_roles_classes_references_and_stages(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    cases = (
        ({"recovery_key_env": plan.primary_key_env}, "must differ"),
        ({"databases": (plan.databases[0], plan.databases[0])}, "database roles"),
        ({"resources": (*plan.resources[:-1], plan.resources[0])}, "resource roles"),
        ({"resources": plan.resources[:-1]}, "at least 7"),
        (
            {"config_references": (plan.config_references[0], plan.config_references[0])},
            "config references",
        ),
        (
            {"continuity_steps": (*plan.continuity_steps[:-1], plan.continuity_steps[0])},
            "continuity stages",
        ),
    )
    for update, message in cases:
        with pytest.raises(ValidationError, match=message):
            RecoveryPlan.model_validate({**plan.model_dump(), **update})

    repeated_classes = tuple(
        source.model_copy(update={"resource_class": ResourceClass.OBJECT_MASTERS})
        for source in plan.resources
    )
    with pytest.raises(ValidationError, match="every required recovery class"):
        RecoveryPlan.model_validate({**plan.model_dump(), "resources": repeated_classes})


def test_plan_requires_canary_and_guard_roles(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    bad_canary_database = plan.commerce_canary.model_copy(update={"database_role": "missing"})
    bad_canary_resource = plan.commerce_canary.model_copy(update={"asset_resource_role": "missing"})
    for update, message in (
        ({"commerce_canary": bad_canary_database}, "canary database"),
        ({"commerce_canary": bad_canary_resource}, "asset resource"),
        ({"deletion_guard": DeletionGuard(database_role="missing")}, "deletion guard"),
    ):
        with pytest.raises(ValidationError, match=message):
            RecoveryPlan.model_validate({**plan.model_dump(), **update})


@pytest.mark.parametrize("path", ["relative.db", "../database.db"])
def test_source_paths_must_be_absolute(tmp_path: Path, path: str) -> None:
    plan = _plan(tmp_path)
    raw = plan.model_dump()
    raw["databases"] = ({"kind": "sqlite_online", "role": "commerce", "source_path": path},)
    with pytest.raises(ValidationError, match="absolute"):
        RecoveryPlan.model_validate(raw)
    with pytest.raises(ValidationError, match="absolute"):
        FilesystemResourceSource(
            kind="filesystem",
            role="assets",
            resource_class=ResourceClass.OBJECT_MASTERS,
            source_path=path,
        )


def test_database_and_config_values_must_remain_environment_references() -> None:
    with pytest.raises(ValidationError, match="pattern"):
        PostgreSQLDatabaseSource(
            kind="postgres_custom",
            role="commerce",
            source_url_env="postgresql://embedded",
            restore_url_env="FLUCTARA_RESTORE_PG_URL",
        )
    with pytest.raises(ValidationError, match="pattern"):
        ConfigReference(environment_name="embedded=value", purpose="database-runtime")


@pytest.mark.parametrize("path", ["/absolute", "../escape", "a//b", "a/./b", "a\\..\\b"])
def test_bundle_entry_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(ValidationError, match="unsafe"):
        BundleEntry(
            role="assets",
            relative_path=path,
            file_kind=BundleFileKind.RESOURCE,
            resource_class=ResourceClass.OBJECT_MASTERS,
            plaintext_size=1,
            plaintext_sha256="a" * 64,
            encrypted_path="payload/00000000.enc",
            encrypted_size=17,
            encrypted_sha256="b" * 64,
            nonce_base64="AAAAAAAAAAAAAAAA",
        )


def test_report_verdict_is_derived_from_checks() -> None:
    check = RecoveryCheck(name="bundle-authentication", state=CheckState.PASSED, count=1)
    communication = ContinuityPreparation(
        stage="incident-open",
        audience="operators",
        channel_reference="ops",
    )
    common = {
        "schema_version": "fluctara.recovery-report.v1",
        "plan_id": "nightly-provider-exit",
        "manifest_sha256": "a" * 64,
        "started_at": NOW,
        "completed_at": NOW,
        "duration_milliseconds": 10,
        "rpo_seconds": 20,
        "maximum_rto_seconds": 1,
        "primary_key_unavailable": True,
        "isolated_restore": True,
        "rollback_ready": True,
        "checks": (check,),
        "communications": (communication, communication, communication),
    }
    assert RecoveryReport.model_validate({**common, "passed": True}).passed
    with pytest.raises(ValidationError, match="verdict"):
        RecoveryReport.model_validate({**common, "passed": False})
    failed = RecoveryCheck(name="bundle-authentication", state=CheckState.FAILED, count=0)
    with pytest.raises(ValidationError, match="verdict"):
        RecoveryReport.model_validate({**common, "checks": (failed,), "passed": True})
    with pytest.raises(ValidationError, match="UTC offset"):
        RecoveryReport.model_validate(
            {**common, "started_at": datetime(2026, 8, 27), "passed": True}
        )
