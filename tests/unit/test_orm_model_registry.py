# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM model registry parity tests
"""Prove schema and runtime parity for the decomposed ORM model registry."""

from __future__ import annotations

import hashlib
import importlib
import json
from datetime import UTC, date, datetime
from typing import Any, cast

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    DefaultClause,
    Float,
    Integer,
    String,
    Table,
    create_engine,
    inspect,
)
from sqlalchemy.orm import Session, configure_mappers

import fluctara.db.models as model_facade
from fluctara.db.models import Base

EXPECTED_MODELS = {
    "identity": (
        "User",
        "Profile",
        "EntSession",
        "Preset",
        "BiometricRecord",
        "ClinicalOutcome",
    ),
    "governance": ("ConsentRecord", "AuditEntry"),
    "notifications": (
        "Notification",
        "NotificationPreference",
        "NotificationRule",
        "NotificationEscalationPolicy",
    ),
    "organisations": (
        "Tenant",
        "TenantMember",
        "ResearchStudy",
        "Report",
        "GroupSession",
        "AnalyticsEvent",
    ),
    "shared": ("GenericStore",),
    "qualification": ("QualificationClaimRecord", "QualificationAuditRecord"),
    "programmes": (
        "ProgrammeRecord",
        "ProgrammeVersionRecord",
        "ProgrammeVersionStateRecord",
        "ProgrammeAssetRecord",
        "ProgrammeSkuRecord",
        "ProgrammeCollectionRecord",
        "ProgrammeCollectionRevisionRecord",
        "ProgrammeAuditRecord",
        "ProgrammeIdempotencyRecord",
    ),
    "commerce": (
        "CommerceOrderRecord",
        "CommercePaymentAttemptRecord",
        "CommerceEntitlementRecord",
        "CommerceDownloadGrantRecord",
        "CommerceEventRecord",
        "CommerceReplayRecord",
        "CommerceCheckoutRecord",
        "CommerceProviderEventRecord",
        "CommerceDeliveryRecord",
        "CommercePurchaseAccessRecord",
        "CommercePurchaseAssetRecord",
        "CommerceWithdrawalRecord",
    ),
    "questionnaires": ("QuestionnaireResponseRecord",),
    "evidence": (
        "EvidenceFrameKeyRecord",
        "EvidenceFrameRecord",
        "EvidenceMigrationRecord",
    ),
    "operations": (
        "OperationalObservationRecord",
        "OperationalAlertRecord",
        "OperationalPageRecord",
        "OperationalProjectionRecord",
        "OperationalReconciliationRecord",
    ),
    "personalisation": (
        "BodyProfileRecord",
        "BodyProfileRevisionRecord",
        "ContextProfileRecord",
        "ContextEventRecord",
        "PersonalDataFieldTombstoneRecord",
        "ConstraintCandidateRecord",
    ),
    "history": (
        "SessionHistoryRecord",
        "SessionHistoryAnnotationRecord",
        "SessionHistorySyncRecord",
    ),
    "cosmic_lab": (
        "CosmicLabExplorationRecord",
        "CosmicLabRevisionRecord",
        "CosmicLabTombstoneRecord",
    ),
    "research": (
        "OutcomeRegistryRevisionRecord",
        "SelfTrackingStudyRecord",
        "SelfTrackingPeriodRecord",
        "SelfTrackingEventRecord",
    ),
    "measure_qualification": ("MeasureQualificationRevisionRecord",),
    "evidence_findings": (
        "EvidenceFindingHeadRecord",
        "EvidenceFindingRevisionRecord",
    ),
    "studio": ("StudioProjectRecord", "StudioRevisionRecord"),
    "integration_identity": ("IntegrationServiceKeyRecord",),
    "user_statistics": ("UserStatisticsSnapshotRecord",),
}

EXPECTED_TABLE_ORDER = (
    "users",
    "profiles",
    "ent_sessions",
    "presets",
    "biometric_records",
    "clinical_outcomes",
    "consent_records",
    "audit_entries",
    "notifications",
    "notification_preferences",
    "notification_rules",
    "notification_escalation_policies",
    "tenants",
    "tenant_members",
    "research_studies",
    "reports",
    "group_sessions",
    "analytics_events",
    "generic_store",
    "qualification_claims",
    "qualification_audit_events",
    "programmes",
    "programme_versions",
    "programme_version_states",
    "programme_assets",
    "programme_skus",
    "programme_collections",
    "programme_collection_revisions",
    "programme_audit_events",
    "programme_idempotency",
    "commerce_orders",
    "commerce_payment_attempts",
    "commerce_entitlements",
    "commerce_download_grants",
    "commerce_events",
    "commerce_replays",
    "commerce_checkouts",
    "commerce_provider_events",
    "commerce_deliveries",
    "commerce_purchase_access",
    "commerce_purchase_assets",
    "commerce_withdrawals",
    "questionnaire_responses",
    "evidence_frame_keys",
    "evidence_frames",
    "evidence_migrations",
    "operational_observations",
    "operational_alerts",
    "operational_pages",
    "operational_projections",
    "operational_reconciliations",
    "body_profiles",
    "body_profile_revisions",
    "context_profiles",
    "context_events",
    "personal_data_field_tombstones",
    "constraint_candidates",
    "session_history_records",
    "session_history_annotations",
    "session_history_sync_operations",
    "cosmic_lab_explorations",
    "cosmic_lab_revisions",
    "cosmic_lab_tombstones",
    "outcome_registry_revisions",
    "self_tracking_studies",
    "self_tracking_periods",
    "self_tracking_events",
    "measure_qualification_revisions",
    "evidence_finding_heads",
    "evidence_finding_revisions",
    "studio_projects",
    "studio_revisions",
    "integration_service_keys",
    "user_statistics_snapshots",
)

EXPECTED_METADATA_SHA256 = "c655cf09b1f0722ff24327e1f398884984452f1a2ec51ce1f414aa82f4c4c2e0"


def _default_fingerprint(value: Any) -> str | None:
    if value is None:
        return None
    argument = value.arg
    if callable(argument):
        name = getattr(argument, "__name__", type(argument).__name__)
        return f"callable:{name}"
    return f"literal:{argument!r}"


def _constraint_fingerprint(constraint: Any) -> dict[str, Any]:
    fingerprint: dict[str, Any] = {
        "kind": type(constraint).__name__,
        "name": constraint.name,
        "columns": [column.name for column in constraint.columns],
    }
    elements = getattr(constraint, "elements", ())
    if elements:
        fingerprint["foreign_keys"] = [
            {
                "local": element.parent.name,
                "remote": element.target_fullname,
                "ondelete": element.ondelete,
                "onupdate": element.onupdate,
                "deferrable": element.deferrable,
                "initially": element.initially,
            }
            for element in elements
        ]
    return fingerprint


def _metadata_fingerprint() -> str:
    configure_mappers()
    tables = []
    for table in Base.metadata.tables.values():
        indexes = [
            {
                "name": index.name,
                "unique": index.unique,
                "columns": [column.name for column in index.columns],
            }
            for index in table.indexes
        ]
        tables.append(
            {
                "name": table.name,
                "schema": table.schema,
                "columns": [
                    {
                        "name": column.name,
                        "type": str(column.type),
                        "nullable": column.nullable,
                        "primary_key": column.primary_key,
                        "autoincrement": column.autoincrement,
                        "unique": column.unique,
                        "index": column.index,
                        "default": _default_fingerprint(column.default),
                        "onupdate": _default_fingerprint(column.onupdate),
                        "server_default": (
                            str(cast(DefaultClause, column.server_default).arg)
                            if column.server_default
                            else None
                        ),
                        "foreign_keys": sorted(
                            foreign_key.target_fullname for foreign_key in column.foreign_keys
                        ),
                    }
                    for column in table.columns
                ],
                "constraints": sorted(
                    (_constraint_fingerprint(constraint) for constraint in table.constraints),
                    key=lambda item: json.dumps(item, sort_keys=True),
                ),
                "indexes": sorted(
                    indexes,
                    key=lambda item: json.dumps(item, sort_keys=True),
                ),
            }
        )

    mappers = []
    for mapper in sorted(Base.registry.mappers, key=lambda item: item.class_.__name__):
        mappers.append(
            {
                "class": mapper.class_.__name__,
                "table": cast(Table, mapper.local_table).name,
                "relationships": [
                    {
                        "key": relationship.key,
                        "target": relationship.mapper.class_.__name__,
                        "direction": relationship.direction.name,
                        "uselist": relationship.uselist,
                        "back_populates": relationship.back_populates,
                        "passive_deletes": relationship.passive_deletes,
                        "cascade": str(relationship.cascade),
                    }
                    for relationship in mapper.relationships
                ],
            }
        )

    snapshot = {
        "table_order": list(Base.metadata.tables),
        "tables": tables,
        "mappers": mappers,
    }
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _column_value(table_name: str, column: Any) -> object:
    seed = hashlib.sha256(f"{table_name}.{column.name}".encode()).hexdigest()
    if isinstance(column.type, Boolean):
        return True
    if isinstance(column.type, Integer):
        # The snapshot table checks internal + external = total.
        snapshot_total = (table_name, column.name) == (
            "user_statistics_snapshots",
            "accounts_total",
        )
        return 2 if snapshot_total else 1
    if isinstance(column.type, Float):
        return 1.25
    if isinstance(column.type, DateTime):
        return datetime(2026, 8, 26, 12, 0, tzinfo=UTC)
    if isinstance(column.type, Date):
        return date(2026, 8, 26)
    if isinstance(column.type, JSON):
        return {"proof": table_name}
    if isinstance(column.type, String):
        length = column.type.length or 64
        return seed[:length]
    raise AssertionError(f"unsupported required column type: {column.type!r}")


def test_facade_preserves_exact_model_inventory_and_registration_order() -> None:
    expected_names = tuple(name for names in EXPECTED_MODELS.values() for name in names)
    assert model_facade.__all__ == ["Base", *expected_names]
    assert list(Base.metadata.tables) == list(EXPECTED_TABLE_ORDER)

    for module_name, names in EXPECTED_MODELS.items():
        owner = importlib.import_module(f"fluctara.db.orm.{module_name}")
        for name in names:
            model = getattr(model_facade, name)
            assert model is getattr(owner, name)
            assert model.__module__ == owner.__name__

    expected_inventory = dict(zip(expected_names, EXPECTED_TABLE_ORDER, strict=True))
    actual_inventory = {
        mapper.class_.__name__: cast(Table, mapper.local_table).name
        for mapper in Base.registry.mappers
    }
    assert actual_inventory == expected_inventory


def test_metadata_fingerprint_and_real_sqlite_reflection_are_exact() -> None:
    assert _metadata_fingerprint() == EXPECTED_METADATA_SHA256

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    database = inspect(engine)
    assert database.get_table_names() == sorted(EXPECTED_TABLE_ORDER)

    for table_name in EXPECTED_TABLE_ORDER:
        table = Base.metadata.tables[table_name]
        reflected_columns = database.get_columns(table_name)
        assert [column["name"] for column in reflected_columns] == [
            column.name for column in table.columns
        ]
        assert database.get_pk_constraint(table_name)["constrained_columns"] == [
            column.name for column in table.primary_key.columns
        ]
        expected_indexes = sorted(
            (
                index.name,
                index.unique,
                tuple(column.name for column in index.columns),
            )
            for index in table.indexes
        )
        reflected_indexes = sorted(
            (
                index["name"],
                index["unique"],
                tuple(index["column_names"]),
            )
            for index in database.get_indexes(table_name)
        )
        assert reflected_indexes == expected_indexes
        expected_foreign_keys = sorted(
            (
                tuple(column.name for column in constraint.columns),
                tuple(element.column.name for element in constraint.elements),
                constraint.referred_table.name,
            )
            for constraint in table.foreign_key_constraints
        )
        reflected_foreign_keys = sorted(
            (
                tuple(foreign_key["constrained_columns"]),
                tuple(foreign_key["referred_columns"]),
                foreign_key["referred_table"],
            )
            for foreign_key in database.get_foreign_keys(table_name)
        )
        assert reflected_foreign_keys == expected_foreign_keys


def test_every_model_persists_and_queries_through_a_real_session() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    mapper_by_table = {
        cast(Table, mapper.local_table).name: mapper for mapper in Base.registry.mappers
    }
    inserted: dict[str, Any] = {}

    with Session(engine) as session:
        for table_name in EXPECTED_TABLE_ORDER:
            mapper = mapper_by_table[table_name]
            values: dict[str, object] = {}
            for column in mapper.local_table.columns:
                if column.foreign_keys:
                    foreign_key = next(iter(column.foreign_keys))
                    remote = inserted[foreign_key.column.table.name]
                    values[column.key] = getattr(remote, foreign_key.column.key)
                elif (
                    column.primary_key
                    and (column.autoincrement is True or column.default or column.server_default)
                    or column.default
                    or column.server_default
                    or column.nullable
                ):
                    continue
                else:
                    values[column.key] = _column_value(table_name, column)

            record = mapper.class_(**values)
            session.add(record)
            session.flush()
            inserted[table_name] = record

        session.commit()
        for table_name, record in inserted.items():
            mapper = mapper_by_table[table_name]
            identity = tuple(
                getattr(record, cast(str, column.key)) for column in mapper.primary_key
            )
            lookup = identity[0] if len(identity) == 1 else identity
            assert session.get(mapper.class_, lookup) is not None

        assert inserted["profiles"].user is inserted["users"]
        assert inserted["presets"].user is inserted["users"]
        assert inserted["ent_sessions"].user is inserted["users"]
        assert inserted["biometric_records"].session is inserted["ent_sessions"]
