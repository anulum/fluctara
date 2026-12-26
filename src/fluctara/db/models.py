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

from fluctara.db._model_registry import Base
from fluctara.db.orm.commerce import (
    CommerceCheckoutRecord,
    CommerceDeliveryRecord,
    CommerceDownloadGrantRecord,
    CommerceEntitlementRecord,
    CommerceEventRecord,
    CommerceOrderRecord,
    CommercePaymentAttemptRecord,
    CommerceProviderEventRecord,
    CommercePurchaseAccessRecord,
    CommercePurchaseAssetRecord,
    CommerceReplayRecord,
    CommerceWithdrawalRecord,
)
from fluctara.db.orm.cosmic_lab import (
    CosmicLabExplorationRecord,
    CosmicLabRevisionRecord,
    CosmicLabTombstoneRecord,
)
from fluctara.db.orm.evidence import (
    EvidenceFrameKeyRecord,
    EvidenceFrameRecord,
    EvidenceMigrationRecord,
)
from fluctara.db.orm.evidence_findings import (
    EvidenceFindingHeadRecord,
    EvidenceFindingRevisionRecord,
)
from fluctara.db.orm.governance import (
    AuditEntry,
    ConsentRecord,
)
from fluctara.db.orm.history import (
    SessionHistoryAnnotationRecord,
    SessionHistoryRecord,
    SessionHistorySyncRecord,
)
from fluctara.db.orm.identity import (
    BiometricRecord,
    ClinicalOutcome,
    EntSession,
    Preset,
    Profile,
    User,
)
from fluctara.db.orm.integration_identity import IntegrationServiceKeyRecord
from fluctara.db.orm.measure_qualification import (
    MeasureQualificationRevisionRecord,
)
from fluctara.db.orm.notifications import (
    Notification,
    NotificationEscalationPolicy,
    NotificationPreference,
    NotificationRule,
)
from fluctara.db.orm.operations import (
    OperationalAlertRecord,
    OperationalObservationRecord,
    OperationalPageRecord,
    OperationalProjectionRecord,
    OperationalReconciliationRecord,
)
from fluctara.db.orm.organisations import (
    AnalyticsEvent,
    GroupSession,
    Report,
    ResearchStudy,
    Tenant,
    TenantMember,
)
from fluctara.db.orm.personalisation import (
    BodyProfileRecord,
    BodyProfileRevisionRecord,
    ConstraintCandidateRecord,
    ContextEventRecord,
    ContextProfileRecord,
    PersonalDataFieldTombstoneRecord,
)
from fluctara.db.orm.programmes import (
    ProgrammeAssetRecord,
    ProgrammeAuditRecord,
    ProgrammeCollectionRecord,
    ProgrammeCollectionRevisionRecord,
    ProgrammeIdempotencyRecord,
    ProgrammeRecord,
    ProgrammeSkuRecord,
    ProgrammeVersionRecord,
    ProgrammeVersionStateRecord,
)
from fluctara.db.orm.qualification import (
    QualificationAuditRecord,
    QualificationClaimRecord,
)
from fluctara.db.orm.questionnaires import (
    QuestionnaireResponseRecord,
)
from fluctara.db.orm.research import (
    OutcomeRegistryRevisionRecord,
    SelfTrackingEventRecord,
    SelfTrackingPeriodRecord,
    SelfTrackingStudyRecord,
)
from fluctara.db.orm.shared import (
    GenericStore,
)
from fluctara.db.orm.studio import StudioProjectRecord, StudioRevisionRecord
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
    "CommerceWithdrawalRecord",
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
