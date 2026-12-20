# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check the section payload schema
"""Keep the research section contract tied to actual exported payloads."""

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from scripts.build_sensory_atlas import SITE

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "schemas/fluctara.sensory-sections.v1.schema.json"
SCRIPT = ROOT / "docs/site/js/atlas-body.js"


def _pack(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8").split("const pack=")[1].split(";")[0]
    data = json.loads(text)
    assert isinstance(data, dict)
    return data


def test_published_and_standalone_contours() -> None:
    """Both delivered representations must carry the same valid reference data."""
    schema = json.loads(SCHEMA.read_bytes())
    Draft202012Validator.check_schema(schema)
    viewer = _pack(SITE / "body.html")
    assert _pack(SCRIPT) == viewer
    Draft202012Validator(schema).validate(viewer)


@pytest.mark.parametrize(
    "defect", ["units", "swap", "layer", "duplicate", "missing", "encoding", "field"]
)
def test_incompatible_sections(defect: str) -> None:
    """Reject incompatible units, model identity, record layout and unexpected private fields."""
    pack = _pack(SCRIPT)
    match defect:
        case "units":
            pack["pix"] = 4.5
        case "swap":
            pack["female"], pack["male"] = pack["male"], pack["female"]
        case "layer":
            pack["male"]["layers"].reverse()
        case "duplicate":
            levels = pack["female"]["levels"]
            levels[2] = levels[1]
        case "missing":
            pack["male"]["levels"].pop()
        case "encoding":
            pack["male"]["packed"] = pack["male"]["packed"][:64] + "!"
        case "field":
            pack["female"]["personal_scan"] = None
        case _:
            pytest.fail(defect)
    assert not Draft202012Validator(json.loads(SCHEMA.read_bytes())).is_valid(pack)


@pytest.mark.parametrize("model", ["female", "male"])
def test_ordered_positions(model: str) -> None:
    """Swapping records or moving a section must not preserve the contract."""
    valid = Draft202012Validator(json.loads(SCHEMA.read_bytes())).is_valid
    pack = _pack(SCRIPT)
    levels = pack[model]["levels"]
    levels[4], levels[5] = levels[5], levels[4]
    assert not valid(pack)
    levels[4], levels[5] = levels[5], levels[4]
    levels[4] += 0.001
    assert not valid(pack)


@pytest.mark.parametrize("suffix", ["A", "AA", "AAA", "AB==", "AAB=", "AAAA\n", "AA=A"])
def test_reject_malformed_quartets(suffix: str) -> None:
    """Reject truncated quartets, non-zero padding bits and trailing newlines."""
    pack = _pack(SCRIPT)
    pack["female"]["packed"] = pack["female"]["packed"][:28] + suffix
    assert not Draft202012Validator(json.loads(SCHEMA.read_bytes())).is_valid(pack)
