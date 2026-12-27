# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The FAIR4RS mapping covers every principle once with a status
"""Keep the FAIR4RS mapping complete: every principle once, each with a known status."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAPPING = ROOT / "docs" / "trust" / "fair4rs.md"
PRINCIPLES = (
    "F1", "F1.1", "F1.2", "F2", "F3", "F4",
    "A1", "A1.1", "A1.2", "A2",
    "I1", "I2",
    "R1", "R1.1", "R1.2", "R2", "R3",
)  # fmt: skip
ROW = re.compile(r"^\| (?P<id>[FAIR]\d(?:\.\d)?)\. .+? \| (?P<status>[A-Za-z]+) \| .+ \|$")


def test_every_principle_appears_once_with_a_known_status() -> None:
    """A missing, repeated or unclassified principle fails."""
    rows = [
        match.groupdict()
        for line in MAPPING.read_text(encoding="utf-8").splitlines()
        if (match := ROW.match(line))
    ]
    assert [row["id"] for row in rows] == list(PRINCIPLES)
    assert {row["status"] for row in rows} <= {"Met", "Partial", "Gap"}


def test_the_number_of_json_schemas_is_the_number_in_the_repository() -> None:
    """The mapping counts every file in ``schemas/`` that is a JSON Schema, and no other."""
    named = re.findall(r"(\d+) JSON Schemas in `schemas/`", MAPPING.read_text(encoding="utf-8"))
    schemas = [path for path in (ROOT / "schemas").rglob("*.json") if path.match("*.schema.json")]
    assert named == [str(len(schemas))]
