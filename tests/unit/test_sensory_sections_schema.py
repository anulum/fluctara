# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check the section payload schema
"""Keep the research section contract tied to actual exported payloads."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from scripts.atlas_sections import read_pack
from scripts.build_sensory_atlas import sections_script

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "docs/site/js/atlas-body-sections.js"
OFFLINE = ROOT / "docs/site/human-holonomic-atlas/offline/body.html.txt"


def _document(version: int) -> dict[str, Any]:
    """Read a published schema."""
    path = ROOT / f"schemas/fluctara.sensory-sections.v{version}.schema.json"
    document: dict[str, Any] = json.loads(path.read_bytes())
    return document


def _schema(version: int) -> Draft202012Validator:
    """Return the checked validator of one version."""
    schema = _document(version)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _pack() -> dict[str, Any]:
    """Return an own copy of the pack that the website loads."""
    text = SCRIPT.read_text(encoding="utf-8").split("self.atlasSections=JSON.parse(")[1]
    data = json.loads(json.loads(text.removesuffix(");\n")))
    assert isinstance(data, dict)
    return data


def test_published_and_standalone_contours() -> None:
    """The website, the saved copy and the reviewed file carry the same valid outlines."""
    _schema(3).validate(_pack())
    saved = OFFLINE.read_text(encoding="utf-8").split('id="wpack">')[1].split("</script>")[0]
    assert json.loads(saved) == _pack() == read_pack()
    assert SCRIPT.read_text(encoding="utf-8") == sections_script(
        json.dumps(_pack(), separators=(",", ":")), target=SCRIPT
    )


def test_saved_copies_keep_their_own_contract() -> None:
    """The former contracts stay published, and no version passes for another."""
    current = _pack()
    for former in (1, 2):
        old = _schema(former)
        assert not old.is_valid(current)
        side = _document(former)["properties"]
        saved = {key: side[key]["const"] for key in side if "const" in side[key]}
        for model in ("female", "male"):
            fixed = side[model]["properties"]
            saved[model] = {
                "levels": fixed["levels"]["const"],
                "layers": fixed["layers"]["const"],
                "packed": "H4sIAAAAAAAAAAMAAAAAAAAAAAA=",
            }
        old.validate(saved)
        assert not _schema(3).is_valid(saved)


@pytest.mark.parametrize(
    "defect", ["units", "swap", "layer", "missing", "end", "only", "encoding", "field", "version"]
)
def test_incompatible_sections(defect: str) -> None:
    """Reject incompatible units, model identity, record layout and unexpected private fields."""
    pack = copy.deepcopy(_pack())
    match defect:
        case "units":
            pack["step"] = 1
        case "swap":
            pack["female"], pack["male"] = pack["male"], pack["female"]
        case "layer":
            pack["male"]["layers"].reverse()
        case "missing":
            pack["male"]["sections"] -= 1
        case "end":
            pack["male"]["end"] += 1
        case "only":
            pack["female"]["atlasOnly"].pop()
        case "encoding":
            pack["male"]["packed"] = pack["male"]["packed"][:64] + "!"
        case "version":
            pack["version"] = 2
        case "field":
            pack["female"]["personal_scan"] = None
        case _:
            pytest.fail(defect)
    assert not _schema(3).is_valid(pack)


@pytest.mark.parametrize("suffix", ["A", "AA", "AAA", "AB==", "AAB=", "AAAA\n", "AA=A"])
def test_reject_malformed_quartets(suffix: str) -> None:
    """Reject truncated quartets, non-zero padding bits and trailing newlines."""
    pack = _pack()
    pack["female"]["packed"] = pack["female"]["packed"][:28] + suffix
    assert not _schema(3).is_valid(pack)
