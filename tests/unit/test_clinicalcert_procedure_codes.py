# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test procedure codes follow their descriptors
"""The reference procedure codes say what their descriptors require, and nothing else.

90875 and 90876 describe psychophysiological therapy incorporating biofeedback *with
psychotherapy*; 90901 describes biofeedback training by any modality. A record is given a
code only when its descriptor names the service and the record shows whatever else the
descriptor needs.
"""

from __future__ import annotations

import json

import pytest

from fluctara.clinicalcert.reference import (
    PROCEDURE_CODES,
    procedure_codes,
    procedure_codes_for_record,
    procedure_codes_naming,
)


def _ids(codes: list[dict[str, str]]) -> list[str]:
    return [code["code"] for code in codes]


def test_descriptors_name_psychotherapy_exactly_where_the_code_needs_it() -> None:
    """90875/90876 need psychotherapy and say so; 90901 needs nothing more."""
    by_code = {code["code"]: code for code in procedure_codes()}
    assert set(by_code) == {"90901", "90875", "90876"}
    for code in ("90875", "90876"):
        assert "with psychotherapy" in by_code[code]["description"]
        assert by_code[code]["also_requires"] == "psychotherapy"
    assert "psychotherapy" not in by_code["90901"]["description"]
    assert by_code["90901"]["also_requires"] == ""
    assert "30 minutes" in by_code["90875"]["description"]
    assert "45 minutes" in by_code["90876"]["description"]


def test_no_rate_and_no_removed_or_unrelated_code_is_published() -> None:
    """No money, no deleted 97532, no health-behaviour codes."""
    text = json.dumps(procedure_codes())
    assert "rate" not in text
    assert not {"97532", "96158", "96159"} & set(_ids(procedure_codes()))


def test_lookup_returns_every_code_whose_descriptor_names_the_service() -> None:
    """The lookup is for a clinician: it names, it does not assign."""
    assert _ids(procedure_codes_naming("Biofeedback")) == ["90901", "90875", "90876"]
    assert _ids(procedure_codes_naming("psychotherapy")) == ["90875", "90876"]
    assert procedure_codes_naming("neurofeedback") == []
    assert procedure_codes_naming("   ") == []


def test_lookup_returns_copies() -> None:
    """Changing an answer does not change the reference."""
    first = procedure_codes_naming("biofeedback")[0]
    first["description"] = "changed"
    assert PROCEDURE_CODES[0]["description"] == "Biofeedback training by any modality"


@pytest.mark.parametrize(
    ("service", "provided", "expected"),
    [
        ("biofeedback", frozenset(), ["90901"]),
        ("Biofeedback", frozenset({"psychotherapy"}), ["90901", "90875", "90876"]),
        ("biofeedback", frozenset({"counselling"}), ["90901"]),
        ("neurofeedback", frozenset({"psychotherapy"}), []),
        ("", frozenset({"psychotherapy"}), []),
    ],
)
def test_a_record_carries_a_code_only_when_it_shows_what_the_descriptor_needs(
    service: str, provided: frozenset[str], expected: list[str]
) -> None:
    """Without psychotherapy on the record, 90875 and 90876 do not apply."""
    assert _ids(procedure_codes_for_record(service, provided=provided)) == expected
