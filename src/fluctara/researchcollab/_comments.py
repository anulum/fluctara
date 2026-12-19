# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Study comments and direct replies
"""Study comments and direct replies."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from fluctara.researchcollab._activity import ActivityFeed
from fluctara.researchcollab._records import (
    ActivityType,
    Comment,
)


class CommentStore:
    """Study comments and direct replies."""

    def __init__(self, feed: ActivityFeed) -> None:
        """Start with no entries."""
        self._comments: dict[str, list[Comment]] = {}
        self._feed = feed

    def add_comment(
        self, study_id: str, author: str, body: str, parent_id: str | None = None
    ) -> Comment:
        """Append a study comment and emit a comment activity entry."""
        cid = uuid.uuid4().hex[:12]
        c = Comment(
            comment_id=cid,
            study_id=study_id,
            author=author,
            body=body,
            parent_id=parent_id,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._comments.setdefault(study_id, []).append(c)
        self._feed.record(study_id, ActivityType.COMMENT_ADDED, author, f"Comment by {author}", cid)
        return c

    def list_comments(self, study_id: str) -> list[dict[str, Any]]:
        """List the comments in one study in insertion order."""
        return [asdict(c) for c in self._comments.get(study_id, [])]

    def get_thread(self, study_id: str, parent_id: str) -> list[dict[str, Any]]:
        """Return the identified comment and its direct replies in one study."""
        return [
            asdict(c)
            for c in self._comments.get(study_id, [])
            if c.parent_id == parent_id or c.comment_id == parent_id
        ]
