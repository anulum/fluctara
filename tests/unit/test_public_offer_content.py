# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offer page copy tests
"""That every offer has copy, that no copy invents a number, and that the five
outcome-claim names are each refused in their own words."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from tools.public_offer_content import (
    BAND_NOTES,
    CARRIER_NOTES,
    CARRIER_PRINCIPLE,
    OFFER_COPY,
    OFFER_STATE_NOTICE,
    PHASE_SHAPE_PRINCIPLE,
    OfferCopy,
)

ROOT = Path(__file__).resolve().parents[2]
OFFERS_PATH = ROOT / "operations/catalogue/build_offers.json"
PLANS_PATH = ROOT / "operations/catalogue/offer_phase_plans.json"

#: Names a reader could take as a promise. The owner has settled that the names
#: stay; the requirement here is that each page says what it is not selling.
OUTCOME_CLAIM_SLUGS = (
    "deep-sleep-induction",
    "study-and-learning-enhancement",
    "528-hz-cellular-healing",
    "natural-pain-relief",
    "sacred-connection",
)

TEXT_FIELDS = ("lede", "signal", "phase_plan", "not_claimed", "suited_to")


def offers() -> list[dict[str, object]]:
    """Return the published build offers."""

    document = json.loads(OFFERS_PATH.read_text(encoding="utf-8"))
    return list(document["offers"])


def phase_plans() -> dict[str, Any]:
    """Return the exported phase plans, which are the truth about each session."""

    return dict(json.loads(PLANS_PATH.read_text(encoding="utf-8"))["plans"])


def carrier_key(value: float) -> str:
    """Return the carrier note key for a frequency, matching the renderer."""

    return f"{value:g}"


# --- coverage in both directions ----------------------------------------------


def test_every_offer_has_copy_and_no_copy_is_orphaned() -> None:
    """A page generated for an offer with no copy would publish an empty page."""

    slugs = {str(offer["slug"]) for offer in offers()}
    assert set(OFFER_COPY) == slugs


def test_every_carrier_in_the_catalogue_has_a_note() -> None:
    """The note is keyed by frequency so three offers on 396 Hz share one text."""

    used = {carrier_key(float(str(offer["carrier_hz"]))) for offer in offers()}
    assert set(CARRIER_NOTES) == used


def test_every_band_in_the_catalogue_has_a_note() -> None:
    bands = {str(offer["band"]) for offer in offers()}
    assert bands <= set(BAND_NOTES)


# --- the copy must not restate what the catalogue owns -------------------------


@pytest.mark.parametrize("slug", sorted(OFFER_COPY))
def test_every_number_in_the_prose_appears_in_the_phase_plan(slug: str) -> None:
    """A number in prose is a second place for it to live, and second places drift.

    Durations, phase counts and rates are written as words throughout, so any
    bare digits in the copy are a frequency. The rule is not absence — a
    programme with its carrier in its own title cannot refuse the claim without
    naming the number — but agreement: every digit sequence must be a beat or a
    carrier this programme's phase plan actually contains.

    The plan is the source, not the offer headline. The headline names only the
    main phase, and the prose legitimately describes phases either side of it.
    """

    plan = phase_plans()[slug]
    allowed = {float(phase["beat_hz"]) for phase in plan["phases"]}
    allowed |= {float(phase["carrier_hz"]) for phase in plan["phases"]}
    body = " ".join(getattr(OFFER_COPY[slug], field) for field in TEXT_FIELDS)
    for written in re.findall(r"\d+(?:\.\d+)?", body):
        assert float(written) in allowed, (
            f"{slug}: prose contains {written}, which is in no phase of this programme"
        )


# --- the names that read as promises ------------------------------------------


@pytest.mark.parametrize("slug", OUTCOME_CLAIM_SLUGS)
def test_an_outcome_claim_name_is_refused_on_its_own_page(slug: str) -> None:
    """The name stays; the page has to say what is not being sold."""

    assert slug in OFFER_COPY, f"{slug} is not in the catalogue any more"
    refusal = OFFER_COPY[slug].not_claimed
    assert len(refusal) > 200, f"{slug}: the refusal is too short to say anything"


def test_the_medical_sounding_programmes_refuse_medical_framing() -> None:
    """Pain and healing are the two names a reader could take as clinical."""

    for slug in ("natural-pain-relief", "528-hz-cellular-healing"):
        refusal = OFFER_COPY[slug].not_claimed.lower()
        assert "not a medical device" in refusal or "no cellular effect" in refusal
        assert "treat" in refusal


def test_the_cognitive_programmes_point_at_the_evidence_record() -> None:
    """Our own record says cognition is the least supported domain. Say so."""

    for slug in ("study-and-learning-enhancement", "deep-focus-and-flow-state"):
        body = OFFER_COPY[slug].not_claimed.lower()
        assert "least supported" in body


# --- shared statements ---------------------------------------------------------


def test_the_carrier_principle_states_the_beat_carries_the_structure() -> None:
    """The one fact a visitor is least likely to know, and most misled about."""

    assert "tonal choice" in CARRIER_PRINCIPLE
    assert "not a functional one" in CARRIER_PRINCIPLE


def test_the_offer_state_notice_says_nothing_is_for_sale() -> None:
    assert "is for sale yet" in OFFER_STATE_NOTICE
    assert OFFER_STATE_NOTICE.startswith("Nothing here")


def test_no_copy_field_is_left_empty() -> None:
    """An empty field renders as a heading with nothing under it."""

    for slug, copy in OFFER_COPY.items():
        assert isinstance(copy, OfferCopy)
        for field in TEXT_FIELDS:
            value = getattr(copy, field)
            assert isinstance(value, str) and len(value.strip()) > 40, f"{slug}.{field}"


def test_the_page_says_the_headline_numbers_are_the_main_phase() -> None:
    """The single fact that stops a reader misreading every programme here."""

    assert "main phase" in PHASE_SHAPE_PRINCIPLE
    assert "not what plays for the whole length" in PHASE_SHAPE_PRINCIPLE


def test_every_programme_opens_in_alpha_as_the_shared_note_claims() -> None:
    """A claim made once for all fifteen has to hold for all fifteen."""

    for slug, plan in phase_plans().items():
        assert plan["phases"][0]["band"] == "alpha", f"{slug} does not open in alpha"
