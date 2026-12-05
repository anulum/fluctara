# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLAlchemy ORM compatibility facade
"""Stable SQLAlchemy ORM import facade.

Model ownership lives in :mod:`fluctara.db.orm`; existing callers may continue
importing from this module.
"""

from __future__ import annotations

# Import order is schema registration order and therefore part of this facade's
# compatibility contract.
# ruff: noqa: I001

from fluctara.db.orm.base import Base
from fluctara.db.orm.identity import (
    User,
    Profile,
    EntSession,
    Preset,
    BiometricRecord,
    ClinicalOutcome,
)
from fluctara.db.orm.governance import (
    ConsentRecord,
    AuditEntry,
)
from fluctara.db.orm.notifications import (
    Notification,
    NotificationPreference,
    NotificationRule,
    NotificationEscalationPolicy,
)
from fluctara.db.orm.organisations import (
    Tenant,
    TenantMember,
    ResearchStudy,
    Report,
    GroupSession,
    AnalyticsEvent,
)
from fluctara.db.orm.shared import (
    GenericStore,
)
from fluctara.db.orm.qualification import (
    QualificationClaimRecord,
    QualificationAuditRecord,
)
from fluctara.db.orm.programmes import (
    ProgrammeRecord,
    ProgrammeVersionRecord,
    ProgrammeVersionStateRecord,
    ProgrammeAssetRecord,
    ProgrammeSkuRecord,
    ProgrammeCollectionRecord,
    ProgrammeCollectionRevisionRecord,
    ProgrammeAuditRecord,
    ProgrammeIdempotencyRecord,
)
from fluctara.db.orm.commerce import (
    CommerceOrderRecord,
    CommercePaymentAttemptRecord,
    CommerceEntitlementRecord,
    CommerceDownloadGrantRecord,
    CommerceEventRecord,
    CommerceReplayRecord,
    CommerceCheckoutRecord,
    CommerceProviderEventRecord,
    CommerceDeliveryRecord,
    CommercePurchaseAccessRecord,
    CommercePurchaseAssetRecord,
)
from fluctara.db.orm.questionnaires import (
    QuestionnaireResponseRecord,
)
from fluctara.db.orm.evidence import (
    EvidenceFrameKeyRecord,
    EvidenceFrameRecord,
    EvidenceMigrationRecord,
)
from fluctara.db.orm.operations import (
    OperationalObservationRecord,
    OperationalAlertRecord,
    OperationalPageRecord,
    OperationalProjectionRecord,
    OperationalReconciliationRecord,
)
from fluctara.db.orm.personalisation import (
    BodyProfileRecord,
    BodyProfileRevisionRecord,
    ContextProfileRecord,
    ContextEventRecord,
    PersonalDataFieldTombstoneRecord,
    ConstraintCandidateRecord,
)
from fluctara.db.orm.history import (
    SessionHistoryRecord,
    SessionHistoryAnnotationRecord,
    SessionHistorySyncRecord,
)
from fluctara.db.orm.cosmic_lab import (
    CosmicLabExplorationRecord,
    CosmicLabRevisionRecord,
    CosmicLabTombstoneRecord,
)
from fluctara.db.orm.research import (
    OutcomeRegistryRevisionRecord,
    SelfTrackingStudyRecord,
    SelfTrackingPeriodRecord,
    SelfTrackingEventRecord,
)
from fluctara.db.orm.measure_qualification import (
    MeasureQualificationRevisionRecord,
)
from fluctara.db.orm.evidence_findings import (
    EvidenceFindingHeadRecord,
    EvidenceFindingRevisionRecord,
)
from fluctara.db.orm.studio import StudioProjectRecord, StudioRevisionRecord
from fluctara.db.orm.integration_identity import IntegrationServiceKeyRecord
from fluctara.db.orm.user_statistics import UserStatisticsSnapshotRecord

__all__ = [
    "Base",
    "User",
    "Profile",
    "EntSession",
    "Preset",
    "BiometricRecord",
    "ClinicalOutcome",
    "ConsentRecord",
    "AuditEntry",
    "Notification",
    "NotificationPreference",
    "NotificationRule",
    "NotificationEscalationPolicy",
    "Tenant",
    "TenantMember",
    "ResearchStudy",
    "Report",
    "GroupSession",
    "AnalyticsEvent",
    "GenericStore",
    "QualificationClaimRecord",
    "QualificationAuditRecord",
    "ProgrammeRecord",
    "ProgrammeVersionRecord",
    "ProgrammeVersionStateRecord",
    "ProgrammeAssetRecord",
    "ProgrammeSkuRecord",
    "ProgrammeCollectionRecord",
    "ProgrammeCollectionRevisionRecord",
    "ProgrammeAuditRecord",
    "ProgrammeIdempotencyRecord",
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
    "QuestionnaireResponseRecord",
    "EvidenceFrameKeyRecord",
    "EvidenceFrameRecord",
    "EvidenceMigrationRecord",
    "OperationalObservationRecord",
    "OperationalAlertRecord",
    "OperationalPageRecord",
    "OperationalProjectionRecord",
    "OperationalReconciliationRecord",
    "BodyProfileRecord",
    "BodyProfileRevisionRecord",
    "ContextProfileRecord",
    "ContextEventRecord",
    "PersonalDataFieldTombstoneRecord",
    "ConstraintCandidateRecord",
    "SessionHistoryRecord",
    "SessionHistoryAnnotationRecord",
    "SessionHistorySyncRecord",
    "CosmicLabExplorationRecord",
    "CosmicLabRevisionRecord",
    "CosmicLabTombstoneRecord",
    "OutcomeRegistryRevisionRecord",
    "SelfTrackingStudyRecord",
    "SelfTrackingPeriodRecord",
    "SelfTrackingEventRecord",
    "MeasureQualificationRevisionRecord",
    "EvidenceFindingHeadRecord",
    "EvidenceFindingRevisionRecord",
    "StudioProjectRecord",
    "StudioRevisionRecord",
    "IntegrationServiceKeyRecord",
    "UserStatisticsSnapshotRecord",
]
