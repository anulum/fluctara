#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Export the phase plan behind every build offer
"""Project each offer's real phase plan into JSON the site generator can read.

An offer advertises one beat and one carrier, and those are the **main phase**
values — not a constant the whole session holds. ``deep_sleep_induction`` opens
in alpha at 10 Hz and only reaches its advertised 2.5 Hz delta twenty minutes
in. A page that showed only the headline numbers would describe a session that
does not exist.

The plan therefore has to reach the page. It cannot reach it by import: the
Pages workflow runs a bare interpreter with no package installed, so a site
generator that imports ``fluctara`` breaks every deploy. This tool imports the
package, reads the templates, and writes JSON. The generator reads the JSON.

``--check`` recomputes the projection and fails if the committed file has gone
stale, so a template edited without re-exporting is caught rather than published.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from fluctara.protocols.templates import PROTOCOL_TEMPLATES  # noqa: E402

PHASE_PLAN_SCHEMA = "fluctara.public-offer-phase-plans.v1"
OFFERS_PATH = REPO / "operations/catalogue/build_offers.json"
PLANS_PATH = REPO / "operations/catalogue/offer_phase_plans.json"

#: Band edges, half-open and gapless, matching ``OFFER_BANDS`` in the catalogue
#: generator. A phase is labelled by the band its beat falls in, so a reader can
#: see a session cross from alpha into delta rather than being told it.
BAND_EDGES: tuple[tuple[str, float, float], ...] = (
    ("delta", 0.5, 4.0),
    ("theta", 4.0, 8.0),
    ("alpha", 8.0, 13.0),
    ("beta", 13.0, 30.0),
)


class PhasePlanError(ValueError):
    """A plan that does not describe the offer it belongs to."""


def band_of(beat_hz: float) -> str:
    """Return the band a beat falls in, or raise if it falls outside them all."""

    for name, low, high in BAND_EDGES:
        if low <= beat_hz < high:
            return name
    raise PhasePlanError(f"{beat_hz} Hz falls outside every published band")


def project() -> dict[str, Any]:
    """Return the phase plan projection for every published offer."""

    offers = json.loads(OFFERS_PATH.read_text(encoding="utf-8"))["offers"]
    plans: dict[str, Any] = {}

    for offer in offers:
        matches = [t for t in PROTOCOL_TEMPLATES.values() if t.name == offer["name"]]
        if len(matches) != 1:
            raise PhasePlanError(f"{offer['slug']}: expected one template named {offer['name']!r}")
        template = matches[0]

        if len(template.phases) != int(offer["phases"]):
            raise PhasePlanError(
                f"{offer['slug']}: offer declares {offer['phases']} phases, "
                f"template has {len(template.phases)}"
            )
        if abs(template.total_duration_minutes - float(offer["minutes"])) > 1e-9:
            raise PhasePlanError(
                f"{offer['slug']}: offer declares {offer['minutes']} minutes, "
                f"template totals {template.total_duration_minutes}"
            )

        elapsed = 0.0
        phases: list[dict[str, Any]] = []
        for phase in template.phases:
            phases.append(
                {
                    "name": phase.name,
                    "role": phase.phase_type,
                    "starts_at_minute": elapsed,
                    "duration_minutes": phase.duration_minutes,
                    "beat_hz": phase.beat_hz,
                    "carrier_hz": phase.carrier_hz,
                    "band": band_of(phase.beat_hz),
                }
            )
            elapsed += phase.duration_minutes

        beats = [p["beat_hz"] for p in phases]
        carriers = [p["carrier_hz"] for p in phases]
        plans[str(offer["slug"])] = {
            "template_id": template.id,
            "phases": phases,
            "bands_crossed": sorted({str(p["band"]) for p in phases}),
            "beat_low_hz": min(beats),
            "beat_high_hz": max(beats),
            "carrier_is_constant": len(set(carriers)) == 1,
            "ends_faster_than_main": beats[-1]
            > max(p["beat_hz"] for p in phases if p["role"] == "main"),
        }

    return {"schema_id": PHASE_PLAN_SCHEMA, "plans": plans}


def render(document: dict[str, Any]) -> str:
    """Return the document as the bytes that belong on disk."""

    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def main() -> int:
    """Command line entry point."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the committed file is stale")
    arguments = parser.parse_args()

    try:
        text = render(project())
    except PhasePlanError as error:
        print(f"offer-phase-plans: FAIL — {error}", file=sys.stderr)
        return 1

    if arguments.check:
        current = PLANS_PATH.read_text(encoding="utf-8") if PLANS_PATH.is_file() else ""
        if current != text:
            print("offer-phase-plans: FAIL — committed projection is stale", file=sys.stderr)
            return 1
        print("offer-phase-plans: PASS (projection matches the templates)")
        return 0

    PLANS_PATH.write_text(text, encoding="utf-8")
    plans = json.loads(text)["plans"]
    total = sum(len(plan["phases"]) for plan in plans.values())
    print(f"offer-phase-plans: PASS ({len(plans)} offers, {total} phases)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
