# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline schema integrity
"""Verify public advisory collection boundaries without issuing a product statement."""

from pathlib import Path

import pytest
from tools.release_advisories import collect


def test_review_requires_pinned_local_schemas(tmp_path: Path) -> None:
    """Reject missing and substituted schema files even for valid JSON inputs."""
    root = Path(__file__).resolve().parents[2]
    sbom = root / "docs/trust/sbom/fluctara-python-runtime.cdx.json"
    product = "pkg:pypi/fluctara@0.3.3"
    pair = [(sbom, sbom)]
    assert collect(product, [], None) == {}
    with pytest.raises(ValueError, match="--schemas"):
        collect(product, pair, None)
    with pytest.raises(FileNotFoundError, match="csaf.json"):
        collect(product, pair, tmp_path)
    (tmp_path / "csaf.json").write_bytes(sbom.read_bytes())
    with pytest.raises(ValueError, match="digest mismatch for csaf.json"):
        collect(product, pair, tmp_path)
