# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data sharing agreements and their lifecycle
"""Data sharing agreements and their lifecycle."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from fluctara.researchcollab._activity import ActivityFeed
from fluctara.researchcollab._records import (
    ActivityType,
    DataSharingAgreement,
    DSAStatus,
)


class AgreementStore:
    """Data sharing agreements and their lifecycle."""

    def __init__(self, feed: ActivityFeed) -> None:
        """Start with no entries."""
        self._dsas: dict[str, DataSharingAgreement] = {}
        self._feed = feed

    def find(self, dsa_id: str) -> DataSharingAgreement | None:
        """Resolve a request against the live agreement without copying its party lists."""
        return self._dsas.get(dsa_id)

    def create_dsa(
        self,
        study_id: str,
        title: str,
        parties: list[str],
        data_types: list[str] | None = None,
        purpose: str = "",
        expires_at: str | None = None,
    ) -> DataSharingAgreement:
        """Create a draft agreement and record its creation in the study feed."""
        did = uuid.uuid4().hex[:12]
        now = datetime.now(UTC).isoformat()
        dsa = DataSharingAgreement(
            dsa_id=did,
            study_id=study_id,
            title=title,
            parties=parties,
            data_types=data_types or [],
            purpose=purpose,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        self._dsas[did] = dsa
        self._feed.record(
            study_id,
            ActivityType.DSA_CREATED,
            parties[0] if parties else "system",
            f"DSA '{title}' created",
            did,
        )
        return dsa

    def get_dsa(self, dsa_id: str) -> dict[str, Any] | None:
        """Return an agreement snapshot by identifier."""
        d = self._dsas.get(dsa_id)
        return asdict(d) if d else None

    def list_dsas(self, study_id: str | None = None) -> list[dict[str, Any]]:
        """List agreement snapshots in creation order."""
        items = list(self._dsas.values())
        if study_id:
            items = [d for d in items if d.study_id == study_id]
        return [asdict(d) for d in items]

    def activate_dsa(self, dsa_id: str) -> DataSharingAgreement | None:
        """Activate a draft or pending-review agreement and record the transition."""
        d = self._dsas.get(dsa_id)
        if not d or d.status not in (DSAStatus.DRAFT, DSAStatus.PENDING_REVIEW):
            return None
        d.status = DSAStatus.ACTIVE
        d.updated_at = datetime.now(UTC).isoformat()
        self._feed.record(
            d.study_id, ActivityType.DSA_ACTIVATED, "system", f"DSA '{d.title}' activated", dsa_id
        )
        return d

    def revoke_dsa(self, dsa_id: str, actor: str = "system") -> DataSharingAgreement | None:
        """Revoke an agreement and record the actor in the study feed."""
        d = self._dsas.get(dsa_id)
        if not d or d.status == DSAStatus.REVOKED:
            return None
        d.status = DSAStatus.REVOKED
        d.updated_at = datetime.now(UTC).isoformat()
        self._feed.record(
            d.study_id, ActivityType.DSA_REVOKED, actor, f"DSA '{d.title}' revoked", dsa_id
        )
        return d
