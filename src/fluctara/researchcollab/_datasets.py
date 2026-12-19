# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Dataset versions in publication order
"""Dataset versions in publication order."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from fluctara.researchcollab._activity import ActivityFeed
from fluctara.researchcollab._records import (
    ActivityType,
    DatasetVersion,
)


class DatasetStore:
    """Dataset versions in publication order."""

    def __init__(self, feed: ActivityFeed) -> None:
        """Start with no entries."""
        self._datasets: dict[str, list[DatasetVersion]] = {}
        self._feed = feed

    def publish_dataset_version(
        self,
        dataset_id: str,
        version_tag: str,
        record_count: int = 0,
        size_bytes: int = 0,
        content_hash: str = "",
        published_by: str = "",
    ) -> DatasetVersion:
        """Register dataset version metadata and emit a dataset activity entry."""
        vid = uuid.uuid4().hex[:12]
        sha = (
            content_hash or hashlib.sha256(f"{dataset_id}:{version_tag}:{vid}".encode()).hexdigest()
        )
        doi_placeholder = f"10.xxxx/fluctara.{dataset_id}.{version_tag}"
        v = DatasetVersion(
            version_id=vid,
            dataset_id=dataset_id,
            version_tag=version_tag,
            record_count=record_count,
            size_bytes=size_bytes,
            sha256=sha,
            doi=doi_placeholder,
            published_by=published_by,
            published_at=datetime.now(UTC).isoformat(),
        )
        self._datasets.setdefault(dataset_id, []).append(v)
        self._feed.record(
            "",
            ActivityType.DATASET_PUBLISHED,
            published_by,
            f"Dataset {dataset_id} v{version_tag} published",
            vid,
        )
        return v

    def list_dataset_versions(self, dataset_id: str) -> list[dict[str, Any]]:
        """List registered versions of one dataset in publication order."""
        return [asdict(v) for v in self._datasets.get(dataset_id, [])]

    def get_dataset_version(self, dataset_id: str, version_tag: str) -> dict[str, Any] | None:
        """Find the earliest registered version with a matching tag."""
        for v in self._datasets.get(dataset_id, []):
            if v.version_tag == version_tag:
                return asdict(v)
        return None
