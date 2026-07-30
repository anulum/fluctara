# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Intervention Evidence Graph Contract
"""Immutable intervention evidence graph revisions without causal inference."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EVIDENCE_GRAPH_SCHEMA_V1 = "fluctara.evidence-graph.v1"
MAX_OBJECTS = 256
MAX_RELATIONS = 512
MAX_METADATA_ITEMS = 16

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
SubjectRef = Annotated[str, Field(pattern=r"^subject:[0-9a-f]{32}$")]
RecordedAt = Annotated[
    str,
    Field(
        min_length=20,
        max_length=40,
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$",
    ),
]
MetadataKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
MetadataValue = (
    bool
    | Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]
    | Annotated[
        str,
        Field(min_length=1, max_length=256, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
    ]
)

_FORBIDDEN_METADATA_FRAGMENTS = (
    "authorization",
    "cookie",
    "credential",
    "email",
    "name",
    "password",
    "phone",
    "sample",
    "secret",
    "subject",
    "token",
    "waveform",
)


class StrictModel(BaseModel):
    """Closed v1 nested record."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class EvidenceObjectKind(StrEnum):
    """Typed authority referenced by one graph revision."""

    PROFILE = "profile"
    CONTEXT = "context"
    PROGRAMME = "programme"
    PROTOCOL_PACKAGE = "protocol_package"
    COMPILER_RUN = "compiler_run"
    SETUP_QUALIFICATION = "setup_qualification"
    DELIVERY_RECEIPT = "delivery_receipt"
    MEASURE = "measure"
    OUTCOME = "outcome"
    ADVERSE_EVENT = "adverse_event"
    CONSENT = "consent"
    CLAIM_STATE = "claim_state"


class EvidenceObjectState(StrEnum):
    """Availability state retained without deleting inconvenient evidence."""

    PRESENT = "present"
    MISSING = "missing"
    WITHDRAWN = "withdrawn"


class EvidenceRelationType(StrEnum):
    """Non-causal relationship between exact evidence objects."""

    PROFILE_DESCRIBES_SUBJECT = "profile_describes_subject"
    CONTEXT_APPLIES_TO = "context_applies_to"
    PROGRAMME_USES_PACKAGE = "programme_uses_package"
    COMPILER_CONSUMED = "compiler_consumed"
    SETUP_QUALIFIED = "setup_qualified"
    RECEIPT_DELIVERED = "receipt_delivered"
    MEASURE_OBSERVED_DURING = "measure_observed_during"
    OUTCOME_REPORTED_FOR = "outcome_reported_for"
    ADVERSE_EVENT_REPORTED_FOR = "adverse_event_reported_for"
    CONSENT_AUTHORIZES = "consent_authorizes"
    SUPPORTS_CLAIM = "supports_claim"
    CONTRADICTS_CLAIM = "contradicts_claim"


class EvidenceObject(StrictModel):
    """One exact versioned object reference."""

    object_id: Identifier
    kind: EvidenceObjectKind
    version: Identifier
    state: EvidenceObjectState
    digest: Digest | None = None
    recorded_at: RecordedAt
    metadata: dict[MetadataKey, MetadataValue] = Field(
        default_factory=dict,
        max_length=MAX_METADATA_ITEMS,
    )

    @model_validator(mode="after")
    def validate_availability(self) -> EvidenceObject:
        """Bind digests to available objects and keep metadata privacy-bounded."""
        if (self.digest is None) != (self.state is EvidenceObjectState.MISSING):
            raise ValueError("missing objects omit digest; present or withdrawn objects require it")
        for key in self.metadata:
            lowered = key.lower()
            if any(fragment in lowered for fragment in _FORBIDDEN_METADATA_FRAGMENTS):
                raise ValueError(
                    f"identifying, secret or waveform metadata key is forbidden: {key!r}"
                )
        return self


class EvidenceRelation(StrictModel):
    """One explicit non-causal relationship between graph objects."""

    relation_id: Identifier
    source_object_id: Identifier
    target_object_id: Identifier
    relation_type: EvidenceRelationType

    @model_validator(mode="after")
    def reject_self_relation(self) -> EvidenceRelation:
        """Reject a relation that adds no lineage information."""
        if self.source_object_id == self.target_object_id:
            raise ValueError("evidence relation cannot target its source")
        return self


class EvidenceGraphRevision(StrictModel):
    """One immutable complete graph revision."""

    schema_id: Literal["fluctara.evidence-graph.v1"] = Field(alias="schema")
    graph_id: Identifier
    revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    subject_ref: SubjectRef
    purpose_id: Identifier
    recorded_at: RecordedAt
    previous_revision_digest: Digest | None = None
    correction_reason: Identifier | None = None
    causal_conclusion: Literal["not_inferred"] = "not_inferred"
    objects: list[EvidenceObject] = Field(min_length=1, max_length=MAX_OBJECTS)
    relations: list[EvidenceRelation] = Field(default_factory=list, max_length=MAX_RELATIONS)

    @model_validator(mode="after")
    def validate_revision(self) -> EvidenceGraphRevision:
        """Resolve references and enforce exact correction lineage."""
        first_revision = self.revision == 1
        if first_revision and (
            self.previous_revision_digest is not None or self.correction_reason is not None
        ):
            raise ValueError("revision one cannot declare correction lineage")
        if not first_revision and (
            self.previous_revision_digest is None or self.correction_reason is None
        ):
            raise ValueError("corrected revisions require previous digest and reason")
        object_ids = [item.object_id for item in self.objects]
        if len(set(object_ids)) != len(object_ids):
            raise ValueError("evidence object IDs must be unique")
        relation_ids = [item.relation_id for item in self.relations]
        if len(set(relation_ids)) != len(relation_ids):
            raise ValueError("evidence relation IDs must be unique")
        known = set(object_ids)
        for relation in self.relations:
            if relation.source_object_id not in known or relation.target_object_id not in known:
                raise ValueError("evidence relation endpoint does not resolve")
        return self


class EvidenceGraphSummary(StrictModel):
    """Derived graph state that preserves absence and contradiction."""

    graph_id: Identifier
    revision: Annotated[int, Field(ge=1)]
    causal_conclusion: Literal["not_inferred"] = "not_inferred"
    missing_object_ids: list[Identifier]
    withdrawn_object_ids: list[Identifier]
    contradictory_claim_ids: list[Identifier]


def parse_evidence_graph(
    data: Mapping[str, Any] | str | bytes,
) -> EvidenceGraphRevision:
    """Parse and validate one canonical evidence graph revision."""
    if isinstance(data, (str, bytes)):
        return EvidenceGraphRevision.model_validate_json(data)
    return EvidenceGraphRevision.model_validate(data)


def canonical_evidence_graph_json(graph: EvidenceGraphRevision) -> str:
    """Return stable sorted compact UTF-8 JSON."""
    return json.dumps(
        graph.model_dump(by_alias=True, mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def evidence_graph_digest(graph: EvidenceGraphRevision) -> str:
    """Return the canonical revision SHA-256 identifier."""
    payload = canonical_evidence_graph_json(graph).encode("utf-8")
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def summarize_evidence_graph(graph: EvidenceGraphRevision) -> EvidenceGraphSummary:
    """Expose missing, withdrawn and contradictory claim evidence without resolving it."""
    states = {item.object_id: item.state for item in graph.objects}
    kinds = {item.object_id: item.kind for item in graph.objects}
    supports = {
        relation.target_object_id
        for relation in graph.relations
        if relation.relation_type is EvidenceRelationType.SUPPORTS_CLAIM
    }
    contradicts = {
        relation.target_object_id
        for relation in graph.relations
        if relation.relation_type is EvidenceRelationType.CONTRADICTS_CLAIM
    }
    return EvidenceGraphSummary(
        graph_id=graph.graph_id,
        revision=graph.revision,
        missing_object_ids=sorted(
            object_id for object_id, state in states.items() if state is EvidenceObjectState.MISSING
        ),
        withdrawn_object_ids=sorted(
            object_id
            for object_id, state in states.items()
            if state is EvidenceObjectState.WITHDRAWN
        ),
        contradictory_claim_ids=sorted(
            object_id
            for object_id in supports & contradicts
            if kinds[object_id] is EvidenceObjectKind.CLAIM_STATE
        ),
    )


__all__ = [
    "EVIDENCE_GRAPH_SCHEMA_V1",
    "EvidenceGraphRevision",
    "EvidenceGraphSummary",
    "EvidenceObject",
    "EvidenceObjectKind",
    "EvidenceObjectState",
    "EvidenceRelation",
    "EvidenceRelationType",
    "canonical_evidence_graph_json",
    "evidence_graph_digest",
    "parse_evidence_graph",
    "summarize_evidence_graph",
]
