# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Requests for access under a data sharing agreement
"""Requests for access under a data sharing agreement."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from fluctara.researchcollab._activity import ActivityFeed
from fluctara.researchcollab._agreements import AgreementStore
from fluctara.researchcollab._records import (
    AccessRequest,
    AccessRequestStatus,
    ActivityType,
)


class AccessStore:
    """Requests for access under a data sharing agreement."""

    def __init__(self, feed: ActivityFeed, agreements: AgreementStore) -> None:
        """Start with no entries."""
        self._access_requests: dict[str, AccessRequest] = {}
        self._feed = feed
        self._agreements = agreements

    def request_access(
        self, dsa_id: str, requester: str, justification: str
    ) -> AccessRequest | None:
        """Store a pending access request against an existing agreement."""
        dsa = self._agreements.find(dsa_id)
        if dsa is None:
            return None
        rid = uuid.uuid4().hex[:12]
        req = AccessRequest(
            request_id=rid,
            dsa_id=dsa_id,
            requester=requester,
            justification=justification,
            requested_at=datetime.now(UTC).isoformat(),
        )
        self._access_requests[rid] = req
        self._feed.record(
            dsa.study_id,
            ActivityType.ACCESS_REQUESTED,
            requester,
            f"Access requested on DSA '{dsa.title}'",
            rid,
        )
        return req

    def review_access(
        self, request_id: str, approved: bool, reviewer: str = "admin", note: str = ""
    ) -> AccessRequest | None:
        """Record a decision and emit the associated activity for a pending request."""
        req = self._access_requests.get(request_id)
        if not req or req.status != AccessRequestStatus.PENDING:
            return None
        req.status = AccessRequestStatus.APPROVED if approved else AccessRequestStatus.DENIED
        req.reviewer = reviewer
        req.review_note = note
        req.reviewed_at = datetime.now(UTC).isoformat()
        dsa = self._agreements.find(req.dsa_id)
        study_id = dsa.study_id if dsa else ""
        atype = ActivityType.ACCESS_APPROVED if approved else ActivityType.ACCESS_DENIED
        self._feed.record(
            study_id,
            atype,
            reviewer,
            f"Access {'approved' if approved else 'denied'} for {req.requester}",
            request_id,
        )
        return req

    def list_access_requests(self, dsa_id: str | None = None) -> list[dict[str, Any]]:
        """List access request snapshots in submission order."""
        items = list(self._access_requests.values())
        if dsa_id:
            items = [r for r in items if r.dsa_id == dsa_id]
        return [asdict(r) for r in items]
