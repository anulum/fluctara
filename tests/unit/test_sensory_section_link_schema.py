# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensory reference link contract
"""Validate the public navigation format against the delivered sampling grid."""

import json
from pathlib import Path

import pytest
from scripts.build_sensory_sections import STEP

from tests.unit.sensory_contracts import contract


@pytest.mark.parametrize("model", ["female", "male"])
def test_reference_boundaries(model: str) -> None:
    """Derive the last legal integer independently of the fragment patterns."""
    source = Path(__file__).resolve().parents[2] / "docs/site/js/atlas-body.js"
    pack = json.loads(source.read_text(encoding="utf-8").split("const pack=")[1].split(";")[0])
    limit = int((pack[model]["levels"][-1] + STEP) * 100)
    valid = contract("sensory-section-link").is_valid
    for height in (0, 1, 9, 10, 99, 100, 999, 1000, 9999, 10000, 15999, 16000, limit - 1, limit):
        assert valid(f"#hra1/{model}/{height}")
    for height in (-1, limit + 1, limit + 10, limit + 100, limit + 1000, 99999):
        assert not valid(f"#hra1/{model}/{height}")


@pytest.mark.parametrize(
    "fragment",
    [
        None,
        0,
        {"model": "female", "height": 1},
        "hra1/male/1",
        "#hra2/male/0",
        "#hra1/scan/1",
        "#hra1/female/01",
        "#hra1/male/00",
        "#hra1/male/",
        "#hra1/male/1.0",
        "#hra1/male/+1",
        "#hra1/male/1e2",
        "#hra1/male/١",
        "#hra1/male/%31",
        "#hra1/male/1\n",
        "#hra1/male/1/extra",
        "#hra1/male/1?id=x",
    ],
)
def test_reject_noncanonical_link(fragment: object) -> None:
    """Only the reference and an unambiguous decimal coordinate may cross tabs."""
    assert not contract("sensory-section-link").is_valid(fragment)
