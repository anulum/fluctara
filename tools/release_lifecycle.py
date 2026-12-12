# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Common Lifecycle Enumeration for the API and web releases
"""Write a per-release CLE document from publication and replacement receipts.

Supply UTC timestamps from the release and deployment records. A tag by
itself establishes neither a publication time nor the end of support for
another build. This command never contacts a service or publishes a file.
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

SCHEMA = "https://tc54.org/schemas/cle/cle-1.0.0.schema.json"
PRODUCTS = {
    "api": ("pypi", "fluctara", "api.fluctara.com"),
    "web": ("npm", "fluctara-app", "app.fluctara.com"),
}
POLICY = "deployed-release-v1"


def stable_version(tag: str) -> tuple[int, ...]:
    """Parse a stable Fluctara release tag for numeric comparisons.

    Parameters
    ----------
    tag : str
        Version prefixed with a lowercase v.

    Returns
    -------
    tuple[int, ...]
        Major, minor and patch numbers.

    Raises
    ------
    ValueError
        The tag is not a canonical stable version.
    """
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag):
        raise ValueError(f"Expected a stable tag such as v0.3.3, got {tag!r}")
    return tuple(map(int, tag[1:].split(".")))


def _utc(value: str) -> str:
    """Require a real UTC instant in the release service's whole-second format."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        raise ValueError("Use UTC timestamps of the form YYYY-MM-DDTHH:MM:SSZ")
    try:
        datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"Invalid calendar date or time {value!r}") from error
    return value


def declaration(
    product: str, tag: str, published: str, replacement: Sequence[str] | None
) -> dict[str, object]:
    """Describe one release and optionally the support transition it completed.

    Parameters
    ----------
    product : str
        Product key from PRODUCTS.
    tag : str
        Published stable tag, including the leading v.
    published : str
        UTC publication time of the release.
    replacement : Sequence[str] or None
        Prior deployed tag, confirmed end of support and announcement time.
        Omit the entire record until all three facts are available.

    Returns
    -------
    dict[str, object]
        Independent ECMA-428 document with newest events first.

    Raises
    ------
    ValueError
        A version, timestamp or event order is invalid.
    """
    scheme, name, service = PRODUCTS[product]
    version = stable_version(tag)
    updated = _utc(published)
    events: list[dict[str, object]] = [
        {
            "id": 1,
            "type": "released",
            "version": tag[1:],
            "published": published,
            "effective": published,
        }
    ]
    if replacement is not None:
        older, effective, announced = replacement
        if stable_version(older) >= version:
            raise ValueError("The replaced release must be older than its successor")
        updated = _utc(announced)
        if not published <= _utc(effective) <= updated:
            raise ValueError("Invalid chronology for publication, replacement and announcement")
        events.insert(
            0,
            {
                "id": 2,
                "type": "endOfSupport",
                "versions": [{"range": f"vers:{scheme}/{older[1:]}"}],
                "supportId": POLICY,
                "effective": effective,
                "published": updated,
            },
        )
    policy = {
        "id": POLICY,
        "description": (
            f"Security fixes cover the release deployed at {service}. "
            "A replacement ends support for the previous deployment."
        ),
    }
    return {
        "$schema": SCHEMA,
        "identifier": f"pkg:{scheme}/{name}",
        "updatedAt": updated,
        "definitions": {"support": [policy]},
        "events": events,
    }


def main(argv: Sequence[str] | None = None) -> None:
    """Write a new declaration without replacing any existing release record.

    Parameters
    ----------
    argv : Sequence[str] or None
        Command arguments. The default reads the process argument list.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=PRODUCTS)
    parser.add_argument("tag")
    parser.add_argument("published", help="Release publication time in UTC")
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--replacement",
        nargs=3,
        metavar=("PREVIOUS_TAG", "SUPPORT_ENDED", "ANNOUNCED"),
        help="Only after a confirmed replacement and its support announcement",
    )
    args = parser.parse_args(argv)
    document = declaration(args.product, args.tag, args.published, args.replacement)
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(document, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
