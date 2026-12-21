# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The anatomy data card describes exactly the packs that ship
"""Keep the sensory anatomy data card in step with the packs, digests and licences that ship."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import get_args

from fluctara import sensory_atlas

ROOT = Path(__file__).resolve().parents[2]
CARD = ROOT / "docs" / "trust" / "data-card-sensory-anatomy.md"
ASSETS = ROOT / "docs" / "site" / "js"
SPDX_TAG = "SPDX-" + "License-Identifier"
"""Split so that REUSE does not read this test's own source as a licence tag."""
ROW = re.compile(
    r"^\| `(?P<pack>\w+)` \| .+ \| (?P<licence>[\w.-]+) \| "
    r"`(?P<builder>[\w/.]+)` \| `(?P<digest>[^`]+)` \|$"
)


def _rows() -> dict[str, dict[str, str]]:
    """Return the card's pack table, keyed by pack name."""
    rows = {}
    for line in CARD.read_text(encoding="utf-8").splitlines():
        match = ROW.match(line)
        if match:
            rows[match["pack"]] = match.groupdict()
    return rows


def test_the_card_lists_every_served_pack_with_its_pinned_digest() -> None:
    """A pack added, removed or rebuilt must be reflected in the card."""
    rows = _rows()
    packs = get_args(sensory_atlas.Pack)
    assert set(rows) == set(packs)
    for pack in packs:
        served = sensory_atlas.reference_pack(pack)
        digest = base64.b64encode(hashlib.sha256(served).digest()).decode("ascii")
        assert rows[pack]["digest"] == digest, pack


def test_each_licence_matches_the_shipped_file_and_its_builder_exists() -> None:
    """The licence column repeats the SPDX line of the data file, and each builder is tracked."""
    for pack, row in _rows().items():
        data = (ASSETS / f"sensory-{pack}-data.js").read_text(encoding="utf-8")
        assert data.splitlines()[0] == f"// {SPDX_TAG}: {row['licence']}", pack
        assert (ROOT / row["builder"]).is_file(), row["builder"]
        assert (ROOT / "LICENSES" / f"{row['licence']}.txt").is_file(), row["licence"]


def test_no_trained_model_ships() -> None:
    """The card's statement that no trained model ships stays true of the tracked tree."""
    weights = {".onnx", ".safetensors", ".pt", ".pth", ".pkl", ".joblib", ".h5", ".tflite", ".gguf"}
    shipped = [
        path.relative_to(ROOT) for path in (ROOT / "src").rglob("*") if path.suffix in weights
    ]
    assert shipped == []
    assert "Fluctara ships no trained model." in CARD.read_text(encoding="utf-8")
