# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Service
"""Source verification and non-mutating evidence-finding orchestration."""

from __future__ import annotations

from collections.abc import Mapping

from fluctara.contracts.evidence_findings import (
    AggregateReport,
    ConcernLevel,
    EvidenceFindingCreate,
    EvidenceFindingKind,
    EvidenceFindingRevision,
    EvidenceFindingRevisionCreate,
    FindingExport,
    FindingImpactSummary,
    FindingIntegrityResult,
    FindingLifecycleChange,
    SourceReference,
)
from fluctara.evidence.graph import EvidenceGraphStore, EvidenceIntegrityError
from fluctara.evidence_findings.policy import aggregate_findings, impact_summary
from fluctara.evidence_findings.store import EvidenceFindingStore, FindingNotFoundError


class FindingSourceNotFoundError(LookupError):
    """Referenced graph, source object or contradiction target is unavailable."""


class FindingSourceIntegrityError(RuntimeError):
    """Referenced evidence graph cannot be authenticated."""


class EvidenceFindingService:
    """Verify exact provenance before writing to the finding ledger."""

    def __init__(
        self,
        store: EvidenceFindingStore,
        graph_store: EvidenceGraphStore,
        *,
        minimum_distinct_subjects: int,
    ) -> None:
        """Connect the finding ledger to the graph used to verify provenance."""
        if not 5 <= minimum_distinct_subjects <= 100:
            raise ValueError("minimum distinct subjects must be between 5 and 100")
        self._store = store
        self._graphs = graph_store
        self._minimum = minimum_distinct_subjects

    def create(
        self,
        owner_id: str,
        operator_id: str,
        request: EvidenceFindingCreate,
    ) -> EvidenceFindingRevision:
        """Verify source and create or replay one finding."""
        self._verify_source(owner_id, request)
        self._verify_contradiction(owner_id, request.finding_id, request.contradicts_finding_id)
        return self._store.create(owner_id, operator_id, request)

    def revise(
        self,
        owner_id: str,
        operator_id: str,
        finding_id: str,
        request: EvidenceFindingRevisionCreate,
    ) -> EvidenceFindingRevision:
        """Verify source and append one exact correction."""
        self._verify_source(owner_id, request)
        self._verify_contradiction(owner_id, finding_id, request.contradicts_finding_id)
        return self._store.revise(owner_id, operator_id, finding_id, request)

    def withdraw(
        self,
        owner_id: str,
        operator_id: str,
        finding_id: str,
        request: FindingLifecycleChange,
    ) -> EvidenceFindingRevision:
        """Append a withdrawal tombstone through the owner-scoped store."""
        return self._store.withdraw(owner_id, operator_id, finding_id, request)

    def pseudonymise(
        self,
        owner_id: str,
        operator_id: str,
        finding_id: str,
        request: FindingLifecycleChange,
    ) -> EvidenceFindingRevision:
        """Append a rights pseudonymisation tombstone without deleting history."""
        return self._store.pseudonymise(owner_id, operator_id, finding_id, request)

    def get(self, owner_id: str, finding_id: str) -> EvidenceFindingRevision:
        """Return one latest owner-scoped finding."""
        return self._store.get(owner_id, finding_id)

    def history(self, owner_id: str, finding_id: str) -> tuple[EvidenceFindingRevision, ...]:
        """Return one complete authenticated immutable history."""
        return self._store.history(owner_id, finding_id)

    def list_current(
        self,
        owner_id: str,
        *,
        kind: EvidenceFindingKind | None = None,
        concern_level: ConcernLevel | None = None,
        limit: int = 100,
    ) -> tuple[EvidenceFindingRevision, ...]:
        """List bounded latest findings using exact optional filters."""
        return self._store.list_current(
            owner_id,
            kind=kind,
            concern_level=concern_level,
            limit=limit,
        )

    def impact(self, owner_id: str, claim_id: str | None = None) -> FindingImpactSummary:
        """Return deterministic review proposals without mutation authority."""
        findings = self._store.all_current(owner_id)
        if claim_id is not None:
            findings = tuple(
                item
                for item in findings
                if item.claim is not None and item.claim.object_id == claim_id
            )
        return impact_summary(findings)

    def aggregate(self, owner_id: str) -> AggregateReport:
        """Return a thresholded owner aggregate with complementary suppression."""
        return aggregate_findings(self._store.all_current(owner_id), self._minimum)

    def verify(self, owner_id: str, finding_id: str) -> FindingIntegrityResult:
        """Authenticate one finding's complete history and head."""
        history = self._store.history(owner_id, finding_id)
        return FindingIntegrityResult(
            finding_id=finding_id,
            verified_revisions=len(history),
            head_sha256=history[-1].finding_sha256,
        )

    def export(self, owner_id: str, finding_id: str) -> FindingExport:
        """Export one bounded pseudonymous finding history."""
        return FindingExport(
            finding_id=finding_id, history=self._store.history(owner_id, finding_id)
        )

    def _verify_source(
        self, owner_id: str, request: EvidenceFindingCreate | EvidenceFindingRevisionCreate
    ) -> None:
        try:
            payload = self._graphs.get_graph(owner_id, request.evidence_graph.graph_id)
        except EvidenceIntegrityError as exc:
            raise FindingSourceIntegrityError("evidence graph integrity unavailable") from exc
        if payload is None:
            raise FindingSourceNotFoundError("evidence source not found")
        graph = payload.get("graph")
        if not isinstance(graph, Mapping):
            raise FindingSourceIntegrityError("evidence graph payload is invalid")
        if (
            graph.get("revision") != request.evidence_graph.revision
            or payload.get("revision_digest") != request.evidence_graph.sha256
            or graph.get("subject_ref") != request.subject_ref
        ):
            raise FindingSourceNotFoundError("exact evidence graph revision not found")
        objects = graph.get("objects")
        if not isinstance(objects, list) or not any(
            self._source_matches(item, request.source) for item in objects
        ):
            raise FindingSourceNotFoundError("exact evidence source object not found")

    def _verify_contradiction(
        self,
        owner_id: str,
        finding_id: str | None,
        contradicted_id: str | None,
    ) -> None:
        if contradicted_id is None:
            return
        if contradicted_id == finding_id:
            raise FindingSourceNotFoundError("finding cannot contradict itself")
        try:
            self._store.get(owner_id, contradicted_id)
        except FindingNotFoundError as exc:
            raise FindingSourceNotFoundError("contradicted finding not found") from exc

    @staticmethod
    def _source_matches(candidate: object, source: SourceReference) -> bool:
        if not isinstance(candidate, Mapping):
            return False
        return (
            candidate.get("object_id") == source.object_id
            and candidate.get("version") == source.version
            and candidate.get("digest") == source.sha256
            and candidate.get("state") != "missing"
        )


__all__ = [
    "EvidenceFindingService",
    "FindingSourceIntegrityError",
    "FindingSourceNotFoundError",
]
