# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Participating sites and enrollment counts
"""Participating sites and enrollment counts."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from fluctara.researchcollab._activity import ActivityFeed
from fluctara.researchcollab._records import (
    ActivityType,
    SiteCoordination,
)


class SiteStore:
    """Participating sites and enrollment counts."""

    def __init__(self, feed: ActivityFeed) -> None:
        """Start with no entries."""
        self._sites: dict[str, SiteCoordination] = {}
        self._feed = feed

    def add_site(
        self, study_id: str, name: str, institution: str, pi_name: str, target_enrollment: int = 0
    ) -> SiteCoordination:
        """Register a planning site and record the principal investigator as actor."""
        sid = uuid.uuid4().hex[:12]
        site = SiteCoordination(
            site_id=sid,
            study_id=study_id,
            name=name,
            institution=institution,
            pi_name=pi_name,
            target_enrollment=target_enrollment,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._sites[sid] = site
        self._feed.record(
            study_id, ActivityType.SITE_ADDED, pi_name, f"Site '{name}' added to study", sid
        )
        return site

    def update_site_status(self, site_id: str, status: str) -> SiteCoordination | None:
        """Set a site's status and record the supplied value in the activity feed."""
        s = self._sites.get(site_id)
        if not s:
            return None
        s.status = status
        self._feed.record(
            s.study_id,
            ActivityType.SITE_STATUS_CHANGED,
            "system",
            f"Site '{s.name}' status changed to {status}",
            site_id,
        )
        return s

    def update_enrollment(self, site_id: str, count: int) -> SiteCoordination | None:
        """Replace a site's current participant count and emit an activity entry."""
        s = self._sites.get(site_id)
        if not s:
            return None
        s.current_enrollment = count
        self._feed.record(
            s.study_id,
            ActivityType.ENROLLMENT_UPDATED,
            "system",
            f"Site '{s.name}' enrollment: {count}/{s.target_enrollment}",
            site_id,
        )
        return s

    def list_sites(self, study_id: str | None = None) -> list[dict[str, Any]]:
        """List site snapshots in registration order."""
        items = list(self._sites.values())
        if study_id:
            items = [s for s in items if s.study_id == study_id]
        return [asdict(s) for s in items]

    def get_site(self, site_id: str) -> dict[str, Any] | None:
        """Return a site snapshot by identifier."""
        s = self._sites.get(site_id)
        return asdict(s) if s else None
