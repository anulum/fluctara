# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Study activity in insertion order
"""Study activity in insertion order."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from fluctara.researchcollab._records import ActivityEntry


class ActivityFeed:
    """Study activity in insertion order."""

    def __init__(self) -> None:
        """Start with no entries."""
        self._activity: list[ActivityEntry] = []

    def record(
        self, study_id: str, activity_type: str, actor: str, summary: str, resource_id: str = ""
    ) -> None:
        """Append a timestamped event for a completed operation."""
        self._activity.append(
            ActivityEntry(
                entry_id=uuid.uuid4().hex[:12],
                study_id=study_id,
                activity_type=activity_type,
                actor=actor,
                summary=summary,
                resource_id=resource_id,
                timestamp=datetime.now(UTC).isoformat(),
            )
        )

    def get_activity_feed(
        self, study_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List the trailing window of the activity feed in insertion order."""
        entries = self._activity
        if study_id:
            entries = [e for e in entries if e.study_id == study_id]
        return [asdict(e) for e in entries[-limit:]]
