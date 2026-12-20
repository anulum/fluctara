# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rights component for the authenticated evidence stores
"""``CMP-INTEGRITY``: export the authenticated evidence stores and keep them on erasure.

Delivery receipts (``delivery.db``), evidence graphs (``evidence-graph.db``) and claim
lifecycles (``claim-lifecycle.db``) are append-only records whose revisions are
HMAC-chained per ``owner_id``, so deleting one breaks the verification of the rest. Until
2026-11-24 no rights component reached them. The owner decided that day to retain them
under a stated legal basis rather than delete them:

- access and portability export the subject's records from every store that exists;
- account erasure keeps them and answers ``retained`` under ``RET-INTEGRITY``. While that
  profile's basis text and period await the owner's confirmation, the receipt's review
  date is ``owner_decision_required``, as for every unapproved profile.

A store that was never created is not created by a rights job.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fluctara.privacy.registry import MANIFEST_VERSION, RETENTION_PROFILES
from fluctara.privacy.rights import AdapterResult, ComponentStatus, RightsOperation

_EXPORT_OPERATIONS = frozenset({RightsOperation.ACCESS, RightsOperation.PORTABILITY})


class IntegrityEvidenceRightsAdapter:
    """Export a subject's receipts, evidence graphs and claims; retain them on erasure."""

    component_id = "CMP-INTEGRITY"
    manifest_version = MANIFEST_VERSION

    def __init__(
        self,
        delivery_store_getter: Callable[[], Any | None],
        evidence_graph_store_getter: Callable[[], Any | None],
        claim_store_getter: Callable[[], Any | None],
    ) -> None:
        """Bind the three store getters; each answers ``None`` for a store never created."""
        self._delivery_store_getter = delivery_store_getter
        self._evidence_graph_store_getter = evidence_graph_store_getter
        self._claim_store_getter = claim_store_getter

    def _records(self, subject_id: str) -> dict[str, list[Any]]:
        """Return the subject's records in every store that exists, each list oldest first.

        Claims are serialised by alias, as the claim routes answer them.
        """
        delivery = self._delivery_store_getter()
        graphs = self._evidence_graph_store_getter()
        claims = self._claim_store_getter()
        lifecycles = [] if claims is None else claims.export_owner(subject_id)
        return {
            "delivery_receipts": [] if delivery is None else delivery.export_owner(subject_id),
            "evidence_graphs": [] if graphs is None else graphs.export_owner(subject_id),
            "claim_lifecycles": [
                [revision.model_dump(mode="json", by_alias=True) for revision in history]
                for history in lifecycles
            ],
        }

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Export on access and portability; on erasure keep every record under RET-INTEGRITY.

        The count is one per receipt, graph and claim. The component declares no other
        operation, so the coordinator sends none.
        """
        del job_id
        records = self._records(subject_id)
        count = sum(len(rows) for rows in records.values())
        if operation in _EXPORT_OPERATIONS:
            return AdapterResult(
                ComponentStatus.COMPLETED, "integrity.exported", count, artifact=records
            )
        if not count:
            return AdapterResult(ComponentStatus.COMPLETED, "integrity.no_subject_rows")
        profile = RETENTION_PROFILES["RET-INTEGRITY"]
        return AdapterResult(
            ComponentStatus.RETAINED,
            "integrity.retained_under_ret-integrity",
            count,
            next_review_at=profile.period if profile.approved else "owner_decision_required",
        )


def _existing_delivery_store() -> Any | None:
    """Return the delivery receipt store if it exists (imported on first use, as routes do)."""
    from fluctara.api.v1.delivery import existing_delivery_store

    return existing_delivery_store()


def _existing_evidence_graph_store() -> Any | None:
    """Return the evidence graph store if it exists (imported on first use)."""
    from fluctara.api.v1.evidence_graph import existing_evidence_graph_store

    return existing_evidence_graph_store()


def _existing_claim_lifecycle_store() -> Any | None:
    """Return the claim lifecycle store if it exists (imported on first use)."""
    from fluctara.api.v1.claims import existing_claim_lifecycle_store

    return existing_claim_lifecycle_store()


def build_integrity_adapter() -> IntegrityEvidenceRightsAdapter:
    """Return the ``CMP-INTEGRITY`` adapter over the process's three evidence stores."""
    return IntegrityEvidenceRightsAdapter(
        _existing_delivery_store, _existing_evidence_graph_store, _existing_claim_lifecycle_store
    )


__all__ = ["IntegrityEvidenceRightsAdapter", "build_integrity_adapter"]
