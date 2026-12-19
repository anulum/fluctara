# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-store rights coordination and public journal API
"""Cross-store rights coordination and public journal API."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, cast

from fluctara.privacy._rights_gate import ProcessingGate
from fluctara.privacy._rights_jobs import RightsJobStore, validate_receipt
from fluctara.privacy._rights_types import (
    _SUCCESS_COMPONENT_STATES,
    RECEIPT_SCHEMA_VERSION,
    RIGHTS_SCHEMA_VERSION,
    AdapterResult,
    ArtifactRehydrationError,
    ComponentStatus,
    GrantStatus,
    JobStatus,
    ProcessingDecision,
    RightsAdapter,
    RightsOperation,
    RunOutcome,
    _canonical_digest,
)
from fluctara.privacy.processing_retirement import retire_processing_under_hold
from fluctara.privacy.registry import (
    COMPONENT_BY_ID,
    COMPONENTS,
    MANIFEST_VERSION,
)


class RightsCoordinator:
    """Validate the manifest and run rights work one component at a time."""

    def __init__(self, store: RightsJobStore, adapters: Sequence[RightsAdapter]) -> None:
        """Bind one adapter per manifest component, failing on any drift."""
        self.store = store
        self._adapters = {adapter.component_id: adapter for adapter in adapters}
        if len(self._adapters) != len(adapters):
            raise RuntimeError("duplicate rights adapter component")
        expected = set(COMPONENT_BY_ID)
        actual = set(self._adapters)
        if actual != expected:
            raise RuntimeError(
                f"rights adapter manifest mismatch missing={sorted(expected - actual)} "
                f"surplus={sorted(actual - expected)}"
            )
        stale = [
            adapter.component_id
            for adapter in adapters
            if adapter.manifest_version != MANIFEST_VERSION
        ]
        if stale:
            raise RuntimeError(f"stale rights adapters: {sorted(stale)}")

    def create_job(
        self,
        subject_id: str,
        operation: RightsOperation,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Create a durable privacy-rights job."""
        return self.store.create_job(subject_id, operation, idempotency_key)

    def run_job(
        self,
        subject_id: str,
        job_id: str,
        *,
        lease_seconds: float = 30.0,
    ) -> RunOutcome | None:
        """Execute a pending privacy-rights job and persist its receipt."""
        job = self.store.get_job(subject_id, job_id)
        if job is None:
            return None
        if job["status"] == JobStatus.COMPLETED.value:
            receipt = self.store.receipt(subject_id, job_id)
            assert receipt is not None
            operation = RightsOperation(job["operation"])
            replay_artifacts = self._rehydrate_artifacts(subject_id, job_id, operation)
            return RunOutcome(receipt, replay_artifacts)
        token = self.store.acquire_lease(
            subject_id,
            job_id,
            lease_seconds=lease_seconds,
        )
        if token is None:
            return None
        operation = RightsOperation(job["operation"])
        if operation == RightsOperation.ERASURE:
            # Capture every component's consent proofs first: once any component erases,
            # the decisions it held are gone (RET-CONSENT-PROOF). A component whose records
            # cannot be read yields no proofs instead of stopping the erasure: the subject's
            # right to erasure outranks the controller's evidence. A failure to store the
            # proofs is not caught; it stops the job like any rights-journal failure.
            for adapter in self._adapters.values():
                collect = getattr(adapter, "consent_proofs", None)
                if not callable(collect):
                    continue
                try:
                    # The adapter contract yields an iterable of proofs; adapters are untyped here.
                    proofs = list(cast(Iterable[Any], collect(subject_id)))
                except Exception:  # adapter boundary, as for process(); nothing is persisted
                    proofs = []
                self.store.retain_consent_proofs(subject_id, job_id, proofs)
            for adapter in self._adapters.values():
                prepare = getattr(adapter, "prepare_erasure", None)
                if callable(prepare):
                    prepare(subject_id, job_id)
        rows = {row["component_id"]: row for row in self.store.component_rows(subject_id, job_id)}
        artifacts: dict[str, Any] = {}
        for component in COMPONENTS:
            current = rows[component.id]
            if current["status"] in _SUCCESS_COMPONENT_STATES:
                artifact = self._rehydrate_artifact(
                    component.id,
                    operation,
                    subject_id,
                    job_id,
                    current["artifact_digest"],
                )
                if artifact is not None:
                    artifacts[component.id] = artifact
                continue
            if operation == RightsOperation.ERASURE:
                hold = self.store.active_hold(subject_id, component.id)
                if hold is not None:
                    try:
                        retire_processing_under_hold(self._adapters[component.id], subject_id)
                        result = AdapterResult(
                            ComponentStatus.RETAINED,
                            f"hold.{hold['reason_code']}",
                            next_review_at=str(hold["review_at"]),
                        )
                    except Exception as exc:
                        result = AdapterResult(
                            ComponentStatus.FAILED,
                            "hold.processing_retirement_failed",
                            exception_code=f"exception.{type(exc).__name__.lower()}",
                            retryable=True,
                        )
                    self.store.record_component(
                        subject_id,
                        job_id,
                        component.id,
                        token,
                        result,
                    )
                    continue
            if operation.value not in component.operations:
                self.store.record_component(
                    subject_id,
                    job_id,
                    component.id,
                    token,
                    AdapterResult(ComponentStatus.NOT_APPLICABLE, "operation.not_supported"),
                )
                continue
            self.store.mark_component_running(subject_id, job_id, component.id, token)
            try:
                result = self._adapters[component.id].process(
                    operation,
                    subject_id,
                    job_id,
                )
            except Exception as exc:  # adapter boundary; messages are never persisted
                result = AdapterResult(
                    ComponentStatus.FAILED,
                    "adapter.exception",
                    exception_code=f"exception.{type(exc).__name__.lower()}",
                    retryable=True,
                )
            if result.artifact is not None:
                artifacts[component.id] = result.artifact
            self.store.record_component(
                subject_id,
                job_id,
                component.id,
                token,
                result,
            )
        receipt = self.store.finalize(subject_id, job_id, token)
        return RunOutcome(receipt, artifacts)

    def _rehydrate_artifacts(
        self,
        subject_id: str,
        job_id: str,
        operation: RightsOperation,
    ) -> dict[str, Any]:
        """Reproduce every digest-bound export artifact of a completed job."""
        rows = self.store.component_rows(subject_id, job_id)
        artifacts: dict[str, Any] = {}
        for row in rows:
            artifact = self._rehydrate_artifact(
                str(row["component_id"]),
                operation,
                subject_id,
                job_id,
                row["artifact_digest"],
            )
            if artifact is not None:
                artifacts[str(row["component_id"])] = artifact
        return artifacts

    def _rehydrate_artifact(
        self,
        component_id: str,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
        expected_digest: str | None,
    ) -> Any | None:
        """Re-run one export component and require its artifact to match the journal."""
        if expected_digest is None or operation not in {
            RightsOperation.ACCESS,
            RightsOperation.PORTABILITY,
        }:
            return None
        component = COMPONENT_BY_ID[component_id]
        if operation.value not in component.operations:
            raise ArtifactRehydrationError("completed export manifest no longer matches")
        try:
            result = self._adapters[component_id].process(operation, subject_id, job_id)
        except Exception as exc:
            raise ArtifactRehydrationError(
                f"completed export component unavailable: {component_id}"
            ) from exc
        if result.artifact is None or _canonical_digest(result.artifact) != expected_digest:
            raise ArtifactRehydrationError(f"completed export artifact changed: {component_id}")
        return result.artifact


__all__ = [
    "AdapterResult",
    "ArtifactRehydrationError",
    "ComponentStatus",
    "GrantStatus",
    "JobStatus",
    "ProcessingDecision",
    "ProcessingGate",
    "RIGHTS_SCHEMA_VERSION",
    "RECEIPT_SCHEMA_VERSION",
    "RightsAdapter",
    "RightsCoordinator",
    "RightsJobStore",
    "RightsOperation",
    "RunOutcome",
    "validate_receipt",
]
