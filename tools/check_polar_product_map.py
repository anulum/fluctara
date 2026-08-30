#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Check the SKU-to-provider product map against the catalogue.
"""Check that every sellable unit is mapped to a provider product, and no more.

`FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON` authorises checkout, one SKU at a time,
against products that already exist at the provider. `config.py` says so plainly:
it never creates or changes a provider product or price. That is a deliberate
boundary — creating what a customer will be charged for lives in the merchant's
own account and not in a deployment.

What is missing on the way to that boundary is anything checking the map is
*complete*. An unmapped SKU does not fail at deploy or at start-up; it fails at
`CommerceTransitionError("order SKU has no sandbox provider product mapping")`,
which is to say at the moment a buyer clicks pay. This tool moves that discovery
to a command you can run before anybody clicks anything.

- `--skeleton` prints the object to fill in, with every SKU and an empty value,
  so a hand-written map cannot silently omit one.
- `--check` reads the environment and reports what is missing, what is extra, and
  what is malformed.

**This tool never contacts the provider and never reads a token.** It compares two
local things: the catalogue and the map. Anything requiring the account is the
owner's to do, and this makes the result of that work verifiable rather than
assumed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]

SKUS_PATH = REPO / "operations/catalogue/offer_skus.json"
ENVIRONMENT_KEY = "FLUCTARA_COMMERCE_POLAR_PRODUCTS_JSON"

#: The other three settings the one-time purchase path needs. Named here because
#: the subscription integration on the production host uses a *different* prefix
#: (`POLAR_ACCESS_TOKEN`, `POLAR_PRODUCT_PRO_MONTHLY`, …) and the two have been
#: mistaken for each other. Configuring one does not configure the other.
COMPANION_KEYS = (
    "FLUCTARA_COMMERCE_POLAR_ACCESS_TOKEN",
    "FLUCTARA_COMMERCE_POLAR_WEBHOOK_SECRET",
    "FLUCTARA_COMMERCE_ASSET_ROOT",
)


def sku_ids() -> list[str]:
    """Return every sellable unit id, in catalogue order."""

    if not SKUS_PATH.is_file():
        shown = SKUS_PATH.relative_to(REPO) if SKUS_PATH.is_relative_to(REPO) else SKUS_PATH
        raise SystemExit(f"missing {shown} — run export_offer_skus.py first")
    document: dict[str, Any] = json.loads(SKUS_PATH.read_text(encoding="utf-8"))
    return [str(sku["sku_id"]) for sku in document["skus"]]


def skeleton() -> str:
    """Return the map to fill in, with one entry per sellable unit."""

    return json.dumps({sku: "" for sku in sku_ids()}, indent=2, sort_keys=True) + "\n"


def check() -> int:
    """Compare the configured map against the catalogue."""

    wanted = sku_ids()
    raw = os.environ.get(ENVIRONMENT_KEY, "").strip()

    if not raw:
        print(f"polar-product-map: FAIL — {ENVIRONMENT_KEY} is not set", file=sys.stderr)
        print(
            f"    {len(wanted)} sellable units need a provider product each; "
            "run with --skeleton for the object to fill in",
            file=sys.stderr,
        )
        return 1

    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError as error:
        print(f"polar-product-map: FAIL — not valid JSON: {error}", file=sys.stderr)
        return 1
    if not isinstance(mapping, dict):
        print("polar-product-map: FAIL — must be a JSON object", file=sys.stderr)
        return 1

    problems = 0
    for sku in wanted:
        value = mapping.get(sku)
        if value is None:
            print(f"    MISSING: {sku}", file=sys.stderr)
            problems += 1
        elif not isinstance(value, str) or not value.strip():
            print(f"    EMPTY: {sku}", file=sys.stderr)
            problems += 1
        elif len(value) > 256:
            print(f"    TOO LONG: {sku}", file=sys.stderr)
            problems += 1

    for sku in sorted(set(mapping) - set(wanted)):
        # Not fatal on its own, but it means the map and the catalogue disagree,
        # and the usual cause is a SKU that was renamed on one side only.
        print(f"    EXTRA (no such sellable unit): {sku}", file=sys.stderr)
        problems += 1

    missing_companions = [key for key in COMPANION_KEYS if not os.environ.get(key, "").strip()]
    if missing_companions:
        print(
            "    NOTE: the map alone does not complete checkout; also unset: "
            + ", ".join(missing_companions),
            file=sys.stderr,
        )

    if problems:
        print(f"polar-product-map: FAIL — {problems} problems", file=sys.stderr)
        return 1
    print(f"polar-product-map: PASS ({len(wanted)} sellable units, each mapped)")
    return 0


def main() -> int:
    """Command line entry point."""

    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--skeleton", action="store_true", help="Print the map to fill in")
    group.add_argument("--check", action="store_true", help="Check the configured map")
    arguments = parser.parse_args()

    if arguments.skeleton:
        print(skeleton(), end="")
        return 0
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
