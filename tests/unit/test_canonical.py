# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Canonical JSON tests
"""The digest rule, and the guard against a second copy of it appearing."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from fluctara.audio.quality import _digest_json
from fluctara.audio.soundscape_library import (
    PASSPORT_CANONICAL_FORMAT,
    _canonical_digest,
)
from fluctara.canonical import (
    CANONICAL_DIGEST_FORMAT,
    DIGEST_FLOAT_DECIMALS,
    bounded_value,
    canonical_digest,
    digest_json,
    document_json,
    quantised_value,
)

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src" / "fluctara"

#: The exact pair that made a passport digest host-dependent: a gated loudness
#: sum agreeing to every decimal that means anything, differing in the last
#: unit in the last place.
LOCAL_LUFS = -19.7108670706652
RUNNER_LUFS = -19.710867070665195


def test_one_ulp_apart_shares_a_digest() -> None:
    """A difference no measure means must not reach the digest."""

    assert math.nextafter(LOCAL_LUFS, 0.0) == RUNNER_LUFS
    assert LOCAL_LUFS != RUNNER_LUFS
    assert canonical_digest({"integrated_lufs": LOCAL_LUFS}) == canonical_digest(
        {"integrated_lufs": RUNNER_LUFS}
    )


def test_a_real_change_still_moves_the_digest() -> None:
    """A digest that cannot move is not a binding."""

    coarser = round(LOCAL_LUFS, 8)
    assert coarser != LOCAL_LUFS
    assert canonical_digest({"integrated_lufs": LOCAL_LUFS}) != canonical_digest(
        {"integrated_lufs": coarser}
    )


def test_document_keeps_numbers_and_digest_form_does_not() -> None:
    """The two encodings are not interchangeable and must not be confused."""

    value = {"lufs": LOCAL_LUFS, "count": 3}
    document = json.loads(document_json(value))
    assert isinstance(document["lufs"], float)
    assert document["lufs"] == LOCAL_LUFS

    hashed = json.loads(digest_json(value))
    assert isinstance(hashed["lufs"], str)
    assert hashed["lufs"] == f"{LOCAL_LUFS:.{DIGEST_FLOAT_DECIMALS}f}"
    assert hashed["count"] == 3


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_values_are_refused(bad: float) -> None:
    """A digest over a non-finite measure would record a failed measurement."""

    with pytest.raises(ValueError, match="finite"):
        canonical_digest({"value": bad})
    with pytest.raises(ValueError):
        document_json({"value": bad})


def test_key_order_and_sequence_type_do_not_change_the_digest() -> None:
    """Serialisation order must not be part of what is being bound."""

    assert canonical_digest({"a": 1, "b": 2}) == canonical_digest({"b": 2, "a": 1})
    assert canonical_digest({"xs": (1.5, 2.5)}) == canonical_digest({"xs": [1.5, 2.5]})


def test_nesting_is_bounded_all_the_way_down() -> None:
    """A float inside a list inside a dict is still a float."""

    assert bounded_value({"a": [{"b": (1.0,)}]}) == {"a": [{"b": ["1.000000000"]}]}


def test_quality_receipt_and_passport_name_the_same_rule() -> None:
    """One format name must mean one encoding, which is what once failed."""

    assert PASSPORT_CANONICAL_FORMAT == CANONICAL_DIGEST_FORMAT
    assert CANONICAL_DIGEST_FORMAT == "sha256-canonical-json-python-f64-9-v1"
    payload = {"lufs": LOCAL_LUFS, "peak": -1.25, "label": "x"}
    assert _digest_json(payload) == canonical_digest(payload)
    assert _canonical_digest(payload) == canonical_digest(payload)


def test_no_second_bounded_canonicaliser_exists_in_the_source_tree() -> None:
    """The original defect was two encoders under one format name.

    Both were correct in isolation and agreed for two sessions. Nothing detected
    the drift because nothing required them to be the same code, so this asserts
    the property directly rather than the behaviour of the copies that exist
    today.
    """

    pattern = re.compile(r"\.9f|sha256-canonical-json")
    offenders = sorted(
        str(path.relative_to(SOURCE_ROOT))
        for path in SOURCE_ROOT.rglob("*.py")
        if path.name != "canonical.py" and pattern.search(path.read_text(encoding="utf-8"))
    )
    assert offenders == [], (
        "bounded canonicalisation must live only in fluctara.canonical; "
        f"found a second definition in: {offenders}"
    )


# --- the document, not only the digest ---------------------------------------


def test_quantising_never_moves_a_digest() -> None:
    """The whole point: bytes stop moving, digests stay where they were.

    If this failed, quantising a stored record would silently invalidate every
    receipt already written against it.
    """

    value = {"lufs": LOCAL_LUFS, "peak": -1.2345678901234, "n": 4, "flag": True}
    assert canonical_digest(quantised_value(value)) == canonical_digest(value)


def test_quantised_values_stay_numbers() -> None:
    """A document people and tools read must not turn its numbers into text."""

    quantised = quantised_value({"lufs": LOCAL_LUFS, "n": 3, "flag": False})
    assert isinstance(quantised["lufs"], float)
    assert quantised["lufs"] == float(f"{LOCAL_LUFS:.{DIGEST_FLOAT_DECIMALS}f}")
    assert quantised["n"] == 3
    assert quantised["flag"] is False


def test_quantisation_is_idempotent() -> None:
    """Applying it twice must not drift, or repeated writes would not agree."""

    once = quantised_value({"lufs": LOCAL_LUFS})
    assert quantised_value(once) == once


def test_one_ulp_apart_quantise_to_the_same_number() -> None:
    """The document property the digest property alone did not give.

    The passport digest was bounded first and the archive still moved, because
    the archive stores the document and the document still held the full-
    precision float. This is the property that closes that.
    """

    assert quantised_value(LOCAL_LUFS) == quantised_value(RUNNER_LUFS)


def test_quantisation_refuses_non_finite_values() -> None:
    with pytest.raises(ValueError, match="finite"):
        quantised_value({"value": float("nan")})
