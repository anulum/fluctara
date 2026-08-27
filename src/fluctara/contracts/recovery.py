# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Disaster Recovery Contracts
"""Closed contracts for portable recovery bundles and isolated drills."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RECOVERY_PLAN_SCHEMA_V1 = "fluctara.recovery-plan.v1"
RECOVERY_MANIFEST_SCHEMA_V1 = "fluctara.recovery-manifest.v1"
RECOVERY_REPORT_SCHEMA_V1 = "fluctara.recovery-report.v1"
MAX_WIRE_INTEGER = 9_007_199_254_740_991

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:+/-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
EnvironmentName = Annotated[
    str,
    Field(min_length=3, max_length=128, pattern=r"^[A-Z][A-Z0-9_]{2,127}$"),
]
WireInteger = Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must include a UTC offset")
    return value.astimezone(UTC)


class RecoveryModel(BaseModel):
    """Closed immutable recovery record."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ResourceClass(StrEnum):
    """Portable non-database evidence classes required by a complete plan."""

    OBJECT_MASTERS = "object_masters"
    PASSPORTS = "passports"
    RECEIPTS = "receipts"
    EVIDENCE = "evidence"
    CATALOGUE_SITE_BUILD = "catalogue_site_build"
    QUEUE_EXPORT = "queue_export"
    USER_EXPORT = "user_export"


class DatabaseKind(StrEnum):
    """Supported database backup and restore mechanisms."""

    SQLITE_ONLINE = "sqlite_online"
    POSTGRES_CUSTOM = "postgres_custom"


class ResourceKind(StrEnum):
    """Supported provider-exit source mechanisms."""

    FILESYSTEM = "filesystem"
    S3_COMPATIBLE = "s3_compatible"


class BundleFileKind(StrEnum):
    """Plaintext role represented by one encrypted bundle payload."""

    SQLITE_DATABASE = "sqlite_database"
    POSTGRES_ARCHIVE = "postgres_archive"
    RESOURCE = "resource"


class CheckState(StrEnum):
    """Outcome of one recovery reconciliation check."""

    PASSED = "passed"
    FAILED = "failed"


class SQLiteDatabaseSource(RecoveryModel):
    """One SQLite database protected through the online backup API."""

    kind: Literal["sqlite_online"]
    role: Identifier
    source_path: str = Field(min_length=1, max_length=4096)

    @field_validator("source_path")
    @classmethod
    def absolute_source(cls, value: str) -> str:
        """Require an unambiguous absolute source path."""

        if not value.startswith("/"):
            raise ValueError("SQLite source_path must be absolute")
        return value


class PostgreSQLDatabaseSource(RecoveryModel):
    """One PostgreSQL database exported as a portable custom archive."""

    kind: Literal["postgres_custom"]
    role: Identifier
    source_url_env: EnvironmentName
    restore_url_env: EnvironmentName
    dump_executable: str = Field(default="pg_dump", min_length=1, max_length=512)
    restore_executable: str = Field(default="pg_restore", min_length=1, max_length=512)


DatabaseSource = Annotated[
    SQLiteDatabaseSource | PostgreSQLDatabaseSource,
    Field(discriminator="kind"),
]


class FilesystemResourceSource(RecoveryModel):
    """One regular-file tree copied into a provider-neutral bundle."""

    kind: Literal["filesystem"]
    role: Identifier
    resource_class: ResourceClass
    source_path: str = Field(min_length=1, max_length=4096)

    @field_validator("source_path")
    @classmethod
    def absolute_source(cls, value: str) -> str:
        """Require an unambiguous absolute source path."""

        if not value.startswith("/"):
            raise ValueError("resource source_path must be absolute")
        return value


class S3ResourceSource(RecoveryModel):
    """One bounded prefix exported from a private S3-compatible origin."""

    kind: Literal["s3_compatible"]
    role: Identifier
    resource_class: ResourceClass
    endpoint_url: str = Field(min_length=12, max_length=512)
    region: Identifier
    bucket: str = Field(min_length=3, max_length=63)
    prefix: str = Field(min_length=1, max_length=1024)
    access_key_env: EnvironmentName
    secret_key_env: EnvironmentName

    @field_validator("prefix")
    @classmethod
    def safe_prefix(cls, value: str) -> str:
        """Normalise a non-traversing object prefix."""

        normalised = value.strip("/")
        if not normalised or ".." in normalised.split("/"):
            raise ValueError("object prefix is unsafe")
        return normalised


ResourceSource = Annotated[
    FilesystemResourceSource | S3ResourceSource,
    Field(discriminator="kind"),
]


class ConfigReference(RecoveryModel):
    """A secret or configuration dependency named without its value."""

    environment_name: EnvironmentName
    purpose: Identifier


class CommerceContinuityCanary(RecoveryModel):
    """Account-scoped canary proving restored entitlement and asset delivery."""

    database_role: Identifier
    asset_resource_role: Identifier
    merchant_id: Identifier
    subject_user_id: Identifier
    entitlement_id: Identifier
    asset_id: Identifier


class DeletionGuard(RecoveryModel):
    """Rights authority whose pending restore tombstones must remain zero."""

    database_role: Identifier


class ContinuityStep(RecoveryModel):
    """Prepared, non-sending continuity communication step."""

    stage: Identifier
    audience: Identifier
    channel_reference: Identifier


class RecoveryPlan(RecoveryModel):
    """Complete operator-authored input for bundle creation and a local drill."""

    schema_version: Literal["fluctara.recovery-plan.v1"]
    plan_id: Identifier
    recovery_point_at: datetime
    maximum_rpo_seconds: int = Field(ge=1, le=31_536_000)
    maximum_rto_seconds: int = Field(ge=1, le=86_400)
    primary_key_env: EnvironmentName
    recovery_key_env: EnvironmentName
    databases: tuple[DatabaseSource, ...] = Field(min_length=1, max_length=32)
    resources: tuple[ResourceSource, ...] = Field(min_length=len(ResourceClass), max_length=64)
    config_references: tuple[ConfigReference, ...] = Field(min_length=1, max_length=64)
    commerce_canary: CommerceContinuityCanary
    deletion_guard: DeletionGuard
    continuity_steps: tuple[ContinuityStep, ...] = Field(min_length=3, max_length=16)

    @field_validator("recovery_point_at")
    @classmethod
    def aware_recovery_point(cls, value: datetime) -> datetime:
        """Normalise the recovery point to UTC."""

        return _aware(value, "recovery_point_at")

    @model_validator(mode="after")
    def complete_and_unambiguous(self) -> RecoveryPlan:
        """Require every recovery class and every referenced role exactly once."""

        if self.primary_key_env == self.recovery_key_env:
            raise ValueError("primary and recovery key references must differ")
        database_roles = [source.role for source in self.databases]
        resource_roles = [source.role for source in self.resources]
        if len(set(database_roles)) != len(database_roles):
            raise ValueError("database roles must be unique")
        if len(set(resource_roles)) != len(resource_roles):
            raise ValueError("resource roles must be unique")
        if {source.resource_class for source in self.resources} != set(ResourceClass):
            raise ValueError("resources must cover every required recovery class")
        if self.commerce_canary.database_role not in database_roles:
            raise ValueError("commerce canary database role is not declared")
        if self.deletion_guard.database_role not in database_roles:
            raise ValueError("deletion guard database role is not declared")
        if self.commerce_canary.asset_resource_role not in resource_roles:
            raise ValueError("commerce canary asset resource role is not declared")
        reference_names = [reference.environment_name for reference in self.config_references]
        if len(set(reference_names)) != len(reference_names):
            raise ValueError("config references must be unique")
        stages = [step.stage for step in self.continuity_steps]
        if len(set(stages)) != len(stages):
            raise ValueError("continuity stages must be unique")
        return self


class BundleEntry(RecoveryModel):
    """Authenticated metadata for one encrypted portable payload."""

    role: Identifier
    relative_path: str = Field(min_length=1, max_length=4096)
    file_kind: BundleFileKind
    resource_class: ResourceClass | None = None
    plaintext_size: WireInteger
    plaintext_sha256: Digest
    encrypted_path: str = Field(min_length=1, max_length=4096)
    encrypted_size: WireInteger
    encrypted_sha256: Digest
    nonce_base64: str = Field(min_length=16, max_length=32)

    @field_validator("relative_path", "encrypted_path")
    @classmethod
    def safe_relative_path(cls, value: str) -> str:
        """Reject absolute and traversing paths in portable records."""

        parts = value.replace("\\", "/").split("/")
        if value.startswith(("/", "\\")) or any(part in {"", ".", ".."} for part in parts):
            raise ValueError("bundle path is unsafe")
        return "/".join(parts)


class RecoveryManifest(RecoveryModel):
    """Authenticated inventory of one encrypted append-only bundle."""

    schema_version: Literal["fluctara.recovery-manifest.v1"]
    plan_id: Identifier
    plan_sha256: Digest
    created_at: datetime
    recovery_point_at: datetime
    maximum_rpo_seconds: int = Field(ge=1, le=31_536_000)
    primary_key_reference: EnvironmentName
    recovery_key_reference: EnvironmentName
    config_references: tuple[ConfigReference, ...]
    entries: tuple[BundleEntry, ...] = Field(min_length=1, max_length=100_000)

    @field_validator("created_at", "recovery_point_at")
    @classmethod
    def aware_timestamp(cls, value: datetime, info: object) -> datetime:
        """Normalise manifest timestamps to UTC."""

        name = getattr(info, "field_name", "timestamp")
        return _aware(value, str(name))


class RecoveryCheck(RecoveryModel):
    """Value-minimised result of one recovery assertion."""

    name: Identifier
    state: CheckState
    count: WireInteger
    digest: Digest | None = None


class ContinuityPreparation(RecoveryModel):
    """Evidence that one communication step was prepared but never sent."""

    stage: Identifier
    audience: Identifier
    channel_reference: Identifier
    state: Literal["prepared_not_sent"] = "prepared_not_sent"


class RecoveryReport(RecoveryModel):
    """Redacted result of an isolated timed recovery drill."""

    schema_version: Literal["fluctara.recovery-report.v1"]
    plan_id: Identifier
    manifest_sha256: Digest
    started_at: datetime
    completed_at: datetime
    duration_milliseconds: WireInteger
    rpo_seconds: WireInteger
    maximum_rto_seconds: WireInteger
    primary_key_unavailable: bool
    isolated_restore: bool
    rollback_ready: bool
    checks: tuple[RecoveryCheck, ...] = Field(min_length=1, max_length=64)
    communications: tuple[ContinuityPreparation, ...] = Field(min_length=3, max_length=16)
    passed: bool

    @field_validator("started_at", "completed_at")
    @classmethod
    def aware_timestamp(cls, value: datetime, info: object) -> datetime:
        """Normalise report timestamps to UTC."""

        name = getattr(info, "field_name", "timestamp")
        return _aware(value, str(name))

    @model_validator(mode="after")
    def verdict_matches_checks(self) -> RecoveryReport:
        """Prevent a passing report from hiding a failed safety property."""

        expected = (
            self.primary_key_unavailable
            and self.isolated_restore
            and self.rollback_ready
            and self.duration_milliseconds <= self.maximum_rto_seconds * 1000
            and all(check.state is CheckState.PASSED for check in self.checks)
        )
        if self.passed != expected:
            raise ValueError("recovery report verdict does not match its checks")
        return self


def canonical_recovery_json(model: RecoveryModel) -> str:
    """Return canonical JSON used by plan and manifest digests."""

    return json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def recovery_digest(model: RecoveryModel) -> str:
    """Return the lowercase SHA-256 digest of a recovery record."""

    return hashlib.sha256(canonical_recovery_json(model).encode()).hexdigest()


__all__ = [
    "BundleEntry",
    "BundleFileKind",
    "CheckState",
    "CommerceContinuityCanary",
    "ConfigReference",
    "ContinuityPreparation",
    "ContinuityStep",
    "DatabaseKind",
    "DeletionGuard",
    "FilesystemResourceSource",
    "PostgreSQLDatabaseSource",
    "RECOVERY_MANIFEST_SCHEMA_V1",
    "RECOVERY_PLAN_SCHEMA_V1",
    "RECOVERY_REPORT_SCHEMA_V1",
    "RecoveryCheck",
    "RecoveryManifest",
    "RecoveryPlan",
    "RecoveryReport",
    "ResourceClass",
    "ResourceKind",
    "S3ResourceSource",
    "SQLiteDatabaseSource",
    "canonical_recovery_json",
    "recovery_digest",
]
