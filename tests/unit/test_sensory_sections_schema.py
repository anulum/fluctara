# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check the section payload schema
"""Keep the research section contract tied to actual exported payloads."""

import base64
import gzip
import json
from itertools import chain
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from scripts.build_sensory_atlas import SITE

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "schemas/fluctara.sensory-sections.v2.schema.json"
FORMER = ROOT / "schemas/fluctara.sensory-sections.v1.schema.json"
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


def test_saved_copies_keep_their_own_contract() -> None:
    """A copy saved before version 2 stays valid, and neither version passes for the other."""
    current = _pack(SCRIPT)
    former = {key: value for key, value in current.items() if key != "version"}
    for model in ("female", "male"):
        planes = gzip.decompress(base64.b64decode(current[model]["packed"], validate=True))
        middle = len(planes) // 2
        words = bytes(chain.from_iterable(zip(planes[:middle], planes[middle:], strict=True)))
        stream = gzip.compress(words, mtime=0)
        former[model] = current[model] | {"packed": base64.b64encode(stream).decode("ascii")}
    new, old = (Draft202012Validator(json.loads(path.read_bytes())) for path in (SCHEMA, FORMER))
    old.check_schema(old.schema)
    assert new.is_valid(current)
    assert old.is_valid(former)
    assert not new.is_valid(former)
    assert not old.is_valid(current)


@pytest.mark.parametrize(
    "defect", ["units", "swap", "layer", "duplicate", "missing", "encoding", "field", "version"]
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
        case "version":
            pack["version"] = 3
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
