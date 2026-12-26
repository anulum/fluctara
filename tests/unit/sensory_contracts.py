# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline landmark contract checks
"""Validate actual CLI payloads against the versioned, self-contained schemas."""

import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


@cache
def contract(name: str, *, version: int = 1) -> Draft202012Validator:
    """Check each contract once and resolve only local definitions."""
    file = (
        Path(__file__).resolve().parents[2] / "schemas" / f"fluctara.{name}.v{version}.schema.json"
    )
    schema = json.loads(file.read_bytes())
    assert schema["$id"] == f"https://fluctara.com/schemas/{file.name}"
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate_report(name: str, report: dict[str, Any]) -> None:
    """Check emitted bytes after decoding and guard against unversioned extensions."""
    validator = contract(name)
    validator.validate(report)
    assert not validator.is_valid(dict(report, schema="unknown.v2"))
    assert not validator.is_valid(dict(report, patient_id="unexpected"))
