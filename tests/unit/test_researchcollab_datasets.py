# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research collaboration datasets
"""Research collaboration datasets through the public suite."""

from __future__ import annotations

from fluctara.researchcollab.suite import ResearchCollabSuite


def test_publish_dataset_version() -> None:
    """Publication assigns an identifier, digest and DOI."""
    eng = ResearchCollabSuite()
    v = eng.publish_dataset_version(
        "ds1",
        "1.0.0",
        record_count=1000,
        size_bytes=5000000,
        published_by="alice",
    )
    assert v.version_id
    assert v.sha256
    assert v.doi is not None


def test_list_and_get_dataset_versions() -> None:
    """Two versions coexist and unknown tags return no match."""
    eng = ResearchCollabSuite()
    eng.publish_dataset_version("ds1", "1.0.0")
    eng.publish_dataset_version("ds1", "1.1.0")
    versions = eng.list_dataset_versions("ds1")
    assert len(versions) == 2
    result = eng.get_dataset_version("ds1", "1.0.0")
    assert result is not None
    assert eng.get_dataset_version("ds1", "9.9.9") is None
