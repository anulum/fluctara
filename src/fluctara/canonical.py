# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Canonical JSON
"""The one canonical JSON encoding, and the distinction that must not be lost.

Two encodings are needed and they are not interchangeable:

``document_json`` writes the document a consumer reads. Numbers stay numbers,
because a receipt handed to the Rust verifier is a document, and bounding its
floats turns them into strings the verifier rejects.

``digest_json`` writes the same value for hashing only, with every float bound
to nine decimals. Independent hosts summing the same samples can differ in the
last unit in the last place; at full precision that difference reaches the
digest and makes it a property of the machine rather than of the data. Nine
decimals is far finer than any quantity here means.

This module exists because those two encodings previously lived as private
copies in separate packages under the same format name. They agreed until one
did not, and a passport digest became host-dependent. Import from here; do not
write a third copy.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

#: Names the digest rule so a verifier reproduces it without guessing.
CANONICAL_DIGEST_FORMAT = "sha256-canonical-json-python-f64-9-v1"

#: Decimal places retained by :func:`digest_json`. Encoded in the format name,
#: so changing it requires a new format identifier.
DIGEST_FLOAT_DECIMALS = 9


def bounded_value(value: Any) -> Any:
    """Return ``value`` with every float rendered at fixed decimal precision."""

    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical values must be finite")
        return f"{value:.{DIGEST_FLOAT_DECIMALS}f}"
    if isinstance(value, list):
        return [bounded_value(item) for item in value]
    if isinstance(value, tuple):
        return [bounded_value(item) for item in value]
    if isinstance(value, dict):
        return {key: bounded_value(item) for key, item in value.items()}
    return value


def quantised_value(value: Any) -> Any:
    """Return ``value`` with every float snapped to the digest's own precision.

    :func:`bounded_value` protects a digest; this protects the document. A
    record that is itself hashed — an archive entry, say — is only reproducible
    if the numbers written into it are, so a measured float must be quantised
    where it is produced rather than where it is hashed.

    Numbers stay numbers, so the record remains readable. Because the result is
    already at this precision, hashing it through :func:`digest_json` yields the
    digest the unquantised value had: quantising never moves a digest, it only
    stops the bytes from moving.
    """

    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical values must be finite")
        return float(f"{value:.{DIGEST_FLOAT_DECIMALS}f}")
    if isinstance(value, list | tuple):
        return [quantised_value(item) for item in value]
    if isinstance(value, dict):
        return {key: quantised_value(item) for key, item in value.items()}
    return value


def document_json(value: Any) -> bytes:
    """Serialise a document exactly as its consumer expects to read it.

    Numbers remain numbers. Use this for anything another program parses.
    """

    return json.dumps(
        value,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def digest_json(value: Any) -> bytes:
    """Serialise a value for hashing only, with bounded float precision.

    Never store this form: it renders numbers as strings and is unreadable as a
    document. It exists to be fed to :func:`canonical_digest`.
    """

    return json.dumps(
        bounded_value(value),
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def canonical_digest(value: Any) -> str:
    """Return the SHA-256 of ``value`` under :data:`CANONICAL_DIGEST_FORMAT`."""

    return hashlib.sha256(digest_json(value)).hexdigest()


__all__ = [
    "CANONICAL_DIGEST_FORMAT",
    "DIGEST_FLOAT_DECIMALS",
    "bounded_value",
    "canonical_digest",
    "digest_json",
    "document_json",
    "quantised_value",
]
