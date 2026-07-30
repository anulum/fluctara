# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared Contracts
"""Versioned cross-runtime contracts owned by the Fluctara core."""

from fluctara.contracts.actuation import (
    ACTUATION_INTENT_SCHEMA_V1,
    INTERVENTION_IR_SCHEMA_V1,
    ActuationIntent,
    InterventionIR,
    canonical_contract_json,
    parse_actuation_contract,
)
from fluctara.contracts.capability import (
    CAPABILITY_DESCRIPTOR_SCHEMA_V1,
    CAPABILITY_EVENT_SCHEMA_V1,
    CAPABILITY_NEGOTIATION_REQUEST_SCHEMA_V1,
    CAPABILITY_NEGOTIATION_RESULT_SCHEMA_V1,
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    CapabilityNegotiationResult,
    DiscoveryEvent,
    canonical_capability_json,
    parse_capability_contract,
)
from fluctara.contracts.delivery import (
    DELIVERY_RECEIPT_SCHEMA_V1,
    DeliveryEvent,
    DeliveryReceipt,
    canonical_delivery_json,
    parse_delivery_receipt,
)
from fluctara.contracts.frames import (
    FRAME_SCHEMA_V1,
    EventFrame,
    FeatureFrame,
    SignalFrame,
    adapt_legacy_sensor_reading,
    parse_frame,
)
from fluctara.contracts.protocol_package import (
    PROTOCOL_COMPILATION_REQUEST_SCHEMA_V1,
    PROTOCOL_COMPILATION_RESULT_SCHEMA_V1,
    PROTOCOL_PACKAGE_SCHEMA_V0,
    PROTOCOL_PACKAGE_SCHEMA_V1,
    LegacyProtocolPackageV0,
    ProtocolCompilationRequest,
    ProtocolCompilationResult,
    ProtocolPackageV1,
    canonical_protocol_package_json,
    migrate_protocol_package_v0,
    rollback_protocol_package_v1,
)
from fluctara.contracts.qualification import (
    QUALIFICATION_AUDIT_SCHEMA_V1,
    QUALIFICATION_CLAIM_SCHEMA_V1,
    QualificationAuditEvent,
    QualificationClaim,
    QualificationEvidence,
    QualificationStatus,
    QualificationTarget,
    canonical_qualification_json,
)

__all__ = [
    "ACTUATION_INTENT_SCHEMA_V1",
    "CAPABILITY_DESCRIPTOR_SCHEMA_V1",
    "CAPABILITY_EVENT_SCHEMA_V1",
    "CAPABILITY_NEGOTIATION_REQUEST_SCHEMA_V1",
    "CAPABILITY_NEGOTIATION_RESULT_SCHEMA_V1",
    "DELIVERY_RECEIPT_SCHEMA_V1",
    "FRAME_SCHEMA_V1",
    "INTERVENTION_IR_SCHEMA_V1",
    "QUALIFICATION_AUDIT_SCHEMA_V1",
    "QUALIFICATION_CLAIM_SCHEMA_V1",
    "PROTOCOL_COMPILATION_REQUEST_SCHEMA_V1",
    "PROTOCOL_COMPILATION_RESULT_SCHEMA_V1",
    "PROTOCOL_PACKAGE_SCHEMA_V0",
    "PROTOCOL_PACKAGE_SCHEMA_V1",
    "ActuationIntent",
    "CapabilityDescriptor",
    "CapabilityNegotiationRequest",
    "CapabilityNegotiationResult",
    "DeliveryEvent",
    "DeliveryReceipt",
    "DiscoveryEvent",
    "EventFrame",
    "FeatureFrame",
    "InterventionIR",
    "LegacyProtocolPackageV0",
    "ProtocolCompilationRequest",
    "ProtocolCompilationResult",
    "ProtocolPackageV1",
    "QualificationAuditEvent",
    "QualificationClaim",
    "QualificationEvidence",
    "QualificationStatus",
    "QualificationTarget",
    "SignalFrame",
    "adapt_legacy_sensor_reading",
    "canonical_contract_json",
    "canonical_capability_json",
    "canonical_delivery_json",
    "canonical_qualification_json",
    "canonical_protocol_package_json",
    "migrate_protocol_package_v0",
    "parse_actuation_contract",
    "parse_capability_contract",
    "parse_delivery_receipt",
    "parse_frame",
    "rollback_protocol_package_v1",
]
