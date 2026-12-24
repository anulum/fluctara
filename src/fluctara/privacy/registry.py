# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy Rights Registry
"""Versioned purpose, retention, and data-subject component registries."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

#: Version of the purpose registry as a whole; it moves with every notice change (2026-12-15.1
#: added PUR-COGNITIVE). A context event, which can hold several purposes, carries it.
PURPOSE_REGISTRY_VERSION = "2026-12-15.1"
#: Notice version of every purpose when each purpose received a version of its own. A purpose
#: whose notice text changes gets a later value in its definition; decisions recorded for any
#: other purpose stay valid.
BASELINE_NOTICE_VERSION = "2026-07-30.1"
RETENTION_REGISTRY_VERSION = "2026-12-15.1"
MANIFEST_VERSION = "2026-12-09.1"


class ProcessingAction(StrEnum):
    """Personal-data actions governed by the same fail-closed decision point."""

    COLLECT = "collect"
    DERIVE = "derive"
    USE = "use"
    EXPORT = "export"
    ONWARD_TRANSFER = "onward_transfer"


@dataclass(frozen=True)
class PurposeDefinition:
    """One processing purpose and its explicit authority mode."""

    id: str
    label: str
    grant_mode: str
    allowed_actions: frozenset[ProcessingAction]
    withdrawal_effect: str
    retention_profile: str
    optional: bool
    recipients: tuple[str, ...] = ("fluctara_service",)
    notice_version: str = BASELINE_NOTICE_VERSION


@dataclass(frozen=True)
class RetentionDefinition:
    """Executable or explicitly unresolved lifecycle for one purpose."""

    id: str
    trigger: str
    action: str
    period: str
    approved: bool


@dataclass(frozen=True)
class ComponentDefinition:
    """One mandatory component of a complete subject-rights job."""

    id: str
    owner: str
    families: tuple[str, ...]
    adapter: str
    operations: frozenset[str]


_ALL_ACTIONS = frozenset(ProcessingAction)
_LOCAL_ACTIONS = frozenset(
    {
        ProcessingAction.COLLECT,
        ProcessingAction.DERIVE,
        ProcessingAction.USE,
        ProcessingAction.EXPORT,
    }
)

PURPOSES: dict[str, PurposeDefinition] = {
    item.id: item
    for item in (
        PurposeDefinition(
            "PUR-ACCOUNT",
            "Account delivery",
            "service_request_or_contract",
            frozenset({ProcessingAction.COLLECT, ProcessingAction.USE, ProcessingAction.EXPORT}),
            "close_or_restrict_account_workflow",
            "RET-ACCOUNT",
            False,
        ),
        PurposeDefinition(
            "PUR-SECURITY",
            "Account and service security",
            "non_consent_basis_owner_profile",
            _ALL_ACTIONS,
            "objection_review_not_silent_deletion",
            "RET-SECURITY",
            False,
            ("fluctara_service", "authorized_security_operators"),
        ),
        PurposeDefinition(
            "PUR-SESSION",
            "Requested session delivery",
            "service_request_or_contract",
            _LOCAL_ACTIONS,
            "stop_future_sessions_and_apply_retention_profile",
            "RET-SESSION",
            False,
        ),
        PurposeDefinition(
            "PUR-PERSONALISE",
            "Optional personalisation",
            "active_grant",
            _LOCAL_ACTIONS,
            "stop_and_delete_or_anonymize_derived_state",
            "RET-PERSONALISE",
            True,
        ),
        PurposeDefinition(
            "PUR-BIOMETRIC",
            "Optional biometric and sensor processing",
            "active_explicit_grant",
            _ALL_ACTIONS,
            "stop_ingest_revoke_provider_and_apply_retention_profile",
            "RET-BIOMETRIC",
            True,
            ("fluctara_service", "connected_device_providers_when_enabled"),
        ),
        # Owner decision 2026-12-03: scored cognitive assessments are kept under their
        # own purpose with an explicit grant and deleted when it ends. Its notice is new, so
        # it carries its own version; the other purposes' choices are untouched.
        PurposeDefinition(
            "PUR-COGNITIVE",
            "Optional storage of cognitive assessment results",
            "active_explicit_grant",
            _LOCAL_ACTIONS,
            "stop_and_delete_stored_results",
            "RET-COGNITIVE",
            True,
            notice_version="2026-12-15.1",
        ),
        PurposeDefinition(
            "PUR-RESEARCH",
            "Optional research participation",
            "active_versioned_research_grant",
            _ALL_ACTIONS,
            "stop_future_processing_and_apply_protocol_disposition",
            "RET-RESEARCH",
            True,
            ("fluctara_service", "approved_research_recipients_only"),
        ),
        PurposeDefinition(
            "PUR-MAIL-REQUIRED",
            "Required account, security and billing mail",
            "service_or_security_basis",
            frozenset(
                {
                    ProcessingAction.COLLECT,
                    ProcessingAction.USE,
                    ProcessingAction.EXPORT,
                    ProcessingAction.ONWARD_TRANSFER,
                }
            ),
            "account_or_objection_workflow",
            "RET-MAIL-REQUIRED",
            False,
            ("fluctara_service", "approved_mail_provider"),
        ),
        PurposeDefinition(
            "PUR-MAIL-OPTIONAL",
            "Optional product, research and marketing mail",
            "active_grant",
            frozenset(
                {
                    ProcessingAction.COLLECT,
                    ProcessingAction.USE,
                    ProcessingAction.EXPORT,
                    ProcessingAction.ONWARD_TRANSFER,
                }
            ),
            "suppress_immediately_and_reconcile_queued_mail",
            "RET-MAIL-OPTIONAL",
            True,
            ("fluctara_service", "approved_mail_provider"),
        ),
        PurposeDefinition(
            "PUR-BILLING",
            "Checkout, subscription, invoice and entitlement administration",
            "service_request_contract_or_legal_obligation_profile",
            _ALL_ACTIONS,
            "cancel_optional_service_and_retain_only_approved_financial_record",
            "RET-BILLING",
            False,
            ("fluctara_service", "configured_billing_provider"),
        ),
        PurposeDefinition(
            "PUR-ANALYTICS",
            "Optional product analytics",
            "active_grant",
            _ALL_ACTIONS,
            "stop_and_delete_or_irreversibly_anonymize",
            "RET-ANALYTICS",
            True,
        ),
        PurposeDefinition(
            "PUR-DEVICE",
            "Connected device and provider operation",
            "active_explicit_grant",
            _ALL_ACTIONS,
            "revoke_disconnect_purge_tokens_and_stop_ingest",
            "RET-DEVICE",
            True,
            ("fluctara_service", "selected_connected_device_providers"),
        ),
        PurposeDefinition(
            "PUR-TELEMETRY",
            "Optional external telemetry",
            "approved_operator_profile_and_applicable_choice",
            _ALL_ACTIONS,
            "stop_forwarding_and_request_processor_deletion",
            "RET-TELEMETRY",
            True,
            ("fluctara_service", "approved_telemetry_processors_when_enabled"),
        ),
        PurposeDefinition(
            "PUR-RIGHTS",
            "Data-subject request fulfilment and evidence",
            "rights_request",
            frozenset(
                {
                    ProcessingAction.COLLECT,
                    ProcessingAction.USE,
                    ProcessingAction.EXPORT,
                    ProcessingAction.ONWARD_TRANSFER,
                }
            ),
            "retain_minimal_request_evidence_under_approved_profile",
            "RET-RIGHTS",
            False,
        ),
    )
}


def _retention(
    id_: str,
    trigger: str,
    action: str,
    period: str,
    *,
    approved: bool = False,
) -> RetentionDefinition:
    """Describe when a retention rule applies and leave it unapproved by default."""
    return RetentionDefinition(id_, trigger, action, period, approved)


RETENTION_PROFILES: dict[str, RetentionDefinition] = {
    item.id: item
    for item in (
        _retention(
            "RET-ACCOUNT", "account_closure_or_valid_erasure", "delete", "owner_decision_required"
        ),
        _retention(
            "RET-SECURITY",
            "event_or_account_closure",
            "owner_decision_required",
            "owner_decision_required",
        ),
        _retention(
            "RET-SESSION",
            "session_end_or_account_closure",
            "owner_decision_required",
            "owner_decision_required",
        ),
        # Owner decision 2026-11-23: a collective (group) room — seats, scores, self-report,
        # notes, bands — is kept until its host deletes it, with no automatic expiry; a member
        # removes their own seat by leaving; an erasure removes the subject's seats in other
        # hosts' rooms and deletes the rooms the subject hosts. Solo sessions stay undecided.
        _retention(
            "RET-GROUP-SESSION",
            "host_deletion_member_leave_or_account_closure",
            "delete",
            "kept_until_the_host_deletes_the_room",
            approved=True,
        ),
        _retention(
            "RET-PERSONALISE",
            "withdrawal_or_account_closure",
            "delete",
            "without_undue_delay_after_validated_request",
            approved=True,
        ),
        # Owner decision 2026-11-19: delete without undue delay; the calibration passport
        # drops its measured anchors when PUR-BIOMETRIC is withdrawn.
        _retention(
            "RET-BIOMETRIC",
            "withdrawal_session_end_or_account_closure",
            "delete",
            "without_undue_delay_after_validated_request",
            approved=True,
        ),
        # Owner decision 2026-12-03: delete stored cognitive results without undue
        # delay when PUR-COGNITIVE is withdrawn or refused, or the account is erased.
        _retention(
            "RET-COGNITIVE",
            "withdrawal_refusal_or_account_closure",
            "delete",
            "without_undue_delay_after_validated_request",
            approved=True,
        ),
        _retention(
            "RET-RESEARCH",
            "protocol_close_withdrawal_or_account_closure",
            "owner_decision_required",
            "protocol_and_owner_decision_required",
        ),
        _retention(
            "RET-MAIL-REQUIRED",
            "delivery_resolution_or_account_closure",
            "owner_decision_required",
            "owner_decision_required",
        ),
        _retention(
            "RET-MAIL-OPTIONAL",
            "withdrawal_or_campaign_end",
            "delete",
            "without_undue_delay_except_minimal_suppression",
            approved=True,
        ),
        _retention(
            "RET-BILLING",
            "transaction_or_relationship_end",
            "legal_hold",
            "market_profile_owner_decision_required",
        ),
        _retention(
            "RET-ANALYTICS", "withdrawal_or_event_expiry", "delete", "owner_decision_required"
        ),
        _retention(
            "RET-DEVICE",
            "disconnect_withdrawal_or_token_expiry",
            "delete",
            "immediate_token_revocation_then_owner_approved_observation_period",
            approved=True,
        ),
        _retention(
            "RET-TELEMETRY", "withdrawal_or_provider_expiry", "delete", "processor_profile_required"
        ),
        _retention(
            "RET-RIGHTS", "request_close", "owner_decision_required", "owner_decision_required"
        ),
        # Owner decision 2026-12-03 (blocked rows, batch 1, #5): an erasure keeps a minimised
        # proof of each consent decision for accountability (GDPR Art. 7(1)): a keyed account
        # hash, the purpose, the decision times and the notice version, with no personal
        # content. The proof is deleted three years after the erasure.
        _retention(
            "RET-CONSENT-PROOF",
            "account_closure_or_valid_erasure",
            "retain_minimised_consent_proof_then_delete",
            "three_years_after_erasure",
            approved=True,
        ),
        # Owner decision 2026-11-24: the authenticated evidence stores (delivery receipts,
        # evidence graphs, claim lifecycles) are retained under a stated legal basis rather
        # than deleted, since their records are HMAC-chained. The basis text and the period
        # await the owner's confirmation; until then the profile stays unapproved.
        _retention(
            "RET-INTEGRITY",
            "account_closure_or_valid_erasure",
            "retain_under_stated_legal_basis",
            "owner_decision_required",
        ),
    )
}


_STANDARD_RIGHTS = frozenset(
    {
        "access",
        "portability",
        "rectification",
        "restriction",
        "objection",
        "withdrawal",
        "erasure",
        "retention",
    }
)

COMPONENTS: tuple[ComponentDefinition, ...] = (
    # First, so that what a forgetter writes (a passport revision without its measured
    # anchors, for example) is then erased by the components below with everything else.
    ComponentDefinition(
        "CMP-BIOMETRIC",
        "RET-BIOMETRIC forgetters (fluctara.privacy.biometric_retention)",
        ("biometric_readings_in_declared_stores_and_process_memory",),
        "BiometricForgetterRightsAdapter",
        frozenset({"erasure"}),
    ),
    ComponentDefinition(
        "CMP-COMPAT-MEMORY",
        "In-memory compat stores in the serving process (fluctara.privacy.compat_memory_erasure)",
        ("non_biometric_compat_process_memory_records",),
        "CompatMemoryRightsAdapter",
        frozenset({"erasure"}),
    ),
    ComponentDefinition(
        "CMP-ORM",
        "CTX-SESSION/CTX-IDENTITY",
        (
            "account_profile",
            "body_and_sensory_profile_revisions",
            "context_profile_events",
            "personal_field_deletion_tombstones",
            "sessions_biometrics",
            "clinical_questionnaires",
            "notifications",
            "tenant_membership_reports",
            "account_audit_metadata",
        ),
        "SQLAlchemyRightsAdapter",
        _STANDARD_RIGHTS,
    ),
    ComponentDefinition(
        "CMP-AUTH",
        "CTX-IDENTITY",
        (
            "auth_identity",
            "refresh_mfa_passkey",
            "verification_recovery",
            "security_attempts_audit",
        ),
        "SQLiteAuthRightsAdapter",
        _STANDARD_RIGHTS - {"withdrawal"},
    ),
    ComponentDefinition(
        "CMP-MAIL",
        "mail domain",
        ("preferences_consents_suppressions", "unsubscribe", "outbox_delivery_inbound"),
        "SQLiteMailRightsAdapter",
        _STANDARD_RIGHTS,
    ),
    ComponentDefinition(
        "CMP-BILLING",
        "CTX-PRODUCT",
        (
            "checkout_subscription_invoice",
            "grants",
            "provider_webhooks",
            "provider_subscription_state",
            "listening_admissions",
            "render_operations_requests_results",
            "studio_export_frozen_inputs_receipts_processing_fences",
        ),
        "SQLiteBillingRightsAdapter",
        _STANDARD_RIGHTS - {"withdrawal"},
    ),
    ComponentDefinition(
        "CMP-AUXILIARY",
        "CTX-SESSION",
        (
            "session_recordings",
            "clinical_adverse_events",
            "research_exports",
            "clinical_session_outcomes",
            "arsis_profiles",
        ),
        "AuxiliaryStoreRightsAdapter",
        _STANDARD_RIGHTS - {"objection"},
    ),
    # Since manifest 2026-11-24.4: exported on access and portability, retained under
    # RET-INTEGRITY on erasure (fluctara.privacy.integrity_adapter).
    ComponentDefinition(
        "CMP-INTEGRITY",
        "CTX-EVIDENCE",
        (
            "delivery_receipts_and_events",
            "evidence_graph_heads_revisions_subject_mappings",
            "claim_lifecycle_heads_revisions",
        ),
        "IntegrityEvidenceRightsAdapter",
        frozenset({"access", "portability", "erasure"}),
    ),
    # Since manifest 2026-11-26.1: the white-label SDK suite (organisations, licences,
    # clinicians, patients, usage, widgets) is stored here instead of process memory.
    ComponentDefinition(
        "CMP-GENERIC",
        "declared GenericStore engine owners",
        (
            "generic_store_owner_rows",
            "group_room_seats_in_rooms_hosted_by_others",
            "sdk_white_label_suite_records",
        ),
        "GenericStoreRightsAdapter",
        _STANDARD_RIGHTS - {"objection"},
    ),
    ComponentDefinition(
        "CMP-DEVICE",
        "CTX-DEVICE",
        ("provider_tokens", "device_registries", "compatibility_samples"),
        "DeviceRightsAdapter",
        _STANDARD_RIGHTS - {"rectification"},
    ),
    ComponentDefinition(
        "CMP-TELEMETRY",
        "CTX-OPERATIONS plus approved processor",
        ("logs_metrics_traces", "external_error_telemetry"),
        "ProcessorRightsAdapter",
        frozenset({"access", "restriction", "objection", "withdrawal", "erasure", "retention"}),
    ),
    ComponentDefinition(
        "CMP-RIGHTS",
        "CTX-RIGHTS",
        # Since manifest 2026-12-09.1: an erasure retains the minimised consent proofs
        # (RET-CONSENT-PROOF) that the coordinator captured before any component deleted.
        ("purpose_grants", "restrictions_objections", "request_evidence", "consent_proofs"),
        "CentralRightsAdapter",
        _STANDARD_RIGHTS,
    ),
    ComponentDefinition(
        "CMP-BACKUP",
        "CTX-OPERATIONS",
        ("backup_inventory", "restore_suppression_tombstone"),
        "BackupTombstoneAdapter",
        frozenset({"access", "restriction", "erasure", "retention", "restore_reconciliation"}),
    ),
)

COMPONENT_BY_ID = {component.id: component for component in COMPONENTS}


def validate_registry() -> None:
    """Fail import/build when a registry link is missing or duplicated."""
    if len(COMPONENT_BY_ID) != len(COMPONENTS):
        raise RuntimeError("duplicate data-subject manifest component")
    missing = {
        purpose.retention_profile
        for purpose in PURPOSES.values()
        if purpose.retention_profile not in RETENTION_PROFILES
    }
    if missing:
        raise RuntimeError(f"missing retention profiles: {sorted(missing)}")
    for purpose in PURPOSES.values():
        if not purpose.allowed_actions:
            raise RuntimeError(f"purpose {purpose.id} has no allowed action")


def notice_version_for(purpose_id: str) -> str:
    """Return the notice version a decision for ``purpose_id`` must carry to be current.

    Parameters
    ----------
    purpose_id : str
        A purpose id. An id the registry does not declare gets the registry version, so that
        the decision point can still answer with its own ``unknown_purpose`` refusal.

    Returns
    -------
    str
        The purpose's own notice version.
    """
    purpose = PURPOSES.get(purpose_id)
    return PURPOSE_REGISTRY_VERSION if purpose is None else purpose.notice_version


def registry_projection() -> dict[str, Any]:
    """Return the value-free live registry projection used by APIs and copy."""
    validate_registry()
    purposes = []
    for purpose in PURPOSES.values():
        row = asdict(purpose)
        row["allowed_actions"] = sorted(action.value for action in purpose.allowed_actions)
        purposes.append(row)
    components = []
    for component in COMPONENTS:
        row = asdict(component)
        row["operations"] = sorted(component.operations)
        components.append(row)
    return {
        "schema_version": "fluctara.rights.registry_projection.v1",
        "purpose_registry_version": PURPOSE_REGISTRY_VERSION,
        "retention_registry_version": RETENTION_REGISTRY_VERSION,
        "manifest_version": MANIFEST_VERSION,
        "purposes": purposes,
        "retention_profiles": [asdict(item) for item in RETENTION_PROFILES.values()],
        "components": components,
    }


def generate_privacy_copy() -> dict[str, Any]:
    """Generate transparent privacy-copy facts from the live registries only."""
    projection = registry_projection()
    purpose_rows = []
    for purpose in PURPOSES.values():
        retention = RETENTION_PROFILES[purpose.retention_profile]
        purpose_rows.append(
            {
                "id": purpose.id,
                "purpose": purpose.label,
                "authority_mode": purpose.grant_mode,
                "optional": purpose.optional,
                "retention_status": "approved" if retention.approved else "owner_decision_required",
                "retention_trigger": retention.trigger,
                "retention_action": retention.action,
                "retention_period": retention.period,
                "withdrawal_or_objection_effect": purpose.withdrawal_effect,
                "recipients": list(purpose.recipients),
            }
        )
    return {
        "schema_version": "fluctara.privacy_copy_facts.v1",
        "effective_versions": {
            "purposes": PURPOSE_REGISTRY_VERSION,
            "retention": RETENTION_REGISTRY_VERSION,
            "manifest": MANIFEST_VERSION,
        },
        "purposes": purpose_rows,
        "data_components": [
            {"id": component.id, "families": list(component.families), "owner": component.owner}
            for component in COMPONENTS
        ],
        "rights": [
            "access",
            "portability",
            "rectification",
            "restriction",
            "objection",
            "withdrawal",
            "erasure",
        ],
        "request_route": "/api/v1/privacy/rights/jobs",
        "contact_route": "/api/v1/privacy/rights/jobs",
        "choices": [
            "grant_or_decline_optional_purposes",
            "withdraw_optional_grant",
            "request_restriction_or_object",
            "request_access_portability_rectification_or_erasure",
        ],
        "limitations": [
            "Unapproved retention periods remain owner_decision_required; no duration is invented.",
            "This registry projection is implementation evidence, not a "
            "jurisdiction-specific compliance opinion.",
        ],
        "registry_schema": projection["schema_version"],
    }


validate_registry()

__all__ = [
    "COMPONENTS",
    "COMPONENT_BY_ID",
    "MANIFEST_VERSION",
    "PURPOSES",
    "BASELINE_NOTICE_VERSION",
    "PURPOSE_REGISTRY_VERSION",
    "RETENTION_PROFILES",
    "RETENTION_REGISTRY_VERSION",
    "ComponentDefinition",
    "ProcessingAction",
    "PurposeDefinition",
    "RetentionDefinition",
    "generate_privacy_copy",
    "notice_version_for",
    "registry_projection",
    "validate_registry",
]
