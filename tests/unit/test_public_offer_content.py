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
from html import unescape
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

from fluctara.protocols.templates import PROTOCOL_TEMPLATES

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
    """The fact is required. Opening with it was not.

    The notice used to begin "Nothing here is for sale yet", which is true and
    which reads as a closed door before the reader has seen what is behind it.
    The test pins the statement rather than the sentence it sits in, so the copy
    can lead with what a reader can do now and still say plainly that nothing is
    priced. What it must never do is omit it.
    """

    assert "Nothing is on sale yet" in OFFER_STATE_NOTICE
    assert "before anything is priced" in OFFER_STATE_NOTICE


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
    assert "first main phase" in PHASE_SHAPE_PRINCIPLE
    plans = phase_plans()
    for offer in offers():
        phases = plans[str(offer["slug"])]["phases"]
        first = next(phase for phase in phases if phase["role"] == "main")
        assert (offer["beat_hz"], offer["carrier_hz"]) == (first["beat_hz"], first["carrier_hz"])


def test_every_programme_opens_in_alpha_as_the_shared_note_claims() -> None:
    """A claim made once for all fifteen has to hold for all fifteen."""

    for slug, plan in phase_plans().items():
        assert plan["phases"][0]["band"] == "alpha", f"{slug} does not open in alpha"


# --- the line a 1996 consent order drew, and this copy stays behind ------------

#: Language about what the *brain* does, as opposed to what the *audio* does.
#: The distinction is not stylistic. A consent order against a light-and-sound
#: entrainment maker charged, among other claims, that a device "coaxes your
#: brain into an Alpha/Theta pattern (brainwaves in the 4-10 Hz range)" and
#: found it unsubstantiated, with consumer refunds ordered. A separate
#: advertising ruling rejected an EEG trial as support for an outcome claim
#: because it showed only transient change in undiagnosed participants with no
#: long-term outcome. Stating the beat a phase runs at is a fact about a
#: waveform; stating what it does to a listener is a claim needing evidence
#: this field does not have.
BRAIN_STATE_LANGUAGE = re.compile(
    r"\b(your brain|the brain|brainwaves?|entrain\w*|coax\w*|"
    r"synchronis\w+ your|tunes? your|shifts? you into|puts? you into|"
    r"induces? (?:a )?(?:state|alpha|theta|delta|gamma)|"
    r"(?:alpha|theta|delta|gamma) state)\b",
    re.IGNORECASE,
)

#: Outcome verbs. Permitted only where they are being refused.
OUTCOME_LANGUAGE = re.compile(
    r"\b(treats?|cures?|heals?|relieves?|"
    r"improves? (?:iq|immune|memory|cognition)|increases? (?:iq|focus))\b",
    re.IGNORECASE,
)


@pytest.mark.parametrize("slug", sorted(OFFER_COPY))
def test_no_programme_says_what_it_does_to_a_brain(slug: str) -> None:
    """Every number in this copy describes a waveform, never a listener."""

    copy = OFFER_COPY[slug]
    for field_name in ("lede", "signal", "phase_plan", "suited_to"):
        text = getattr(copy, field_name)
        found = BRAIN_STATE_LANGUAGE.search(text)
        assert found is None, f"{slug}.{field_name} claims a brain state: {found.group(0)!r}"


@pytest.mark.parametrize("slug", sorted(OFFER_COPY))
def test_an_outcome_verb_appears_only_where_it_is_being_refused(slug: str) -> None:
    """``does not diagnose, treat, cure or prevent`` is the permitted use."""

    copy = OFFER_COPY[slug]
    for field_name in ("lede", "signal", "phase_plan", "suited_to"):
        found = OUTCOME_LANGUAGE.search(getattr(copy, field_name))
        assert found is None, f"{slug}.{field_name} claims an outcome: {found.group(0)!r}"

    refusal = copy.not_claimed
    for match in OUTCOME_LANGUAGE.finditer(refusal):
        preceding = refusal[max(0, match.start() - 40) : match.start()].lower()
        assert "not" in preceding or "never" in preceding, (
            f"{slug}.not_claimed uses {match.group(0)!r} without refusing it"
        )


def test_the_shared_notes_only_name_brainwave_language_to_disown_it() -> None:
    """Qualify any reference to brain states in the shared audio descriptions."""

    for band, note in BAND_NOTES.items():
        for match in BRAIN_STATE_LANGUAGE.finditer(note):
            window = note[match.start() : match.start() + 200].lower()
            assert "overstate" in window or "not" in window, (
                f"BAND_NOTES[{band}] uses {match.group(0)!r} without qualifying it"
            )


def test_the_carrier_and_phase_principles_stay_on_the_waveform() -> None:
    for name, block in (("carrier", CARRIER_PRINCIPLE), ("phase shape", PHASE_SHAPE_PRINCIPLE)):
        assert BRAIN_STATE_LANGUAGE.search(block) is None, name
        assert OUTCOME_LANGUAGE.search(block) is None, name


# --- a preview control that cannot work is worse than no control --------------

SITE = ROOT / "docs/site"
MEDIA_ORIGIN = "https://app.fluctara.com"


def test_phase_table_distinguishes_centring_from_a_location() -> None:
    """Show the two template descriptions without renaming any recorded phase."""

    use_description = {("pre_performance", "induction"), ("instant_calm", "emergence")}
    for slug, plan in phase_plans().items():
        template = PROTOCOL_TEMPLATES[plan["template_id"]]
        expected = []
        for phase, source in zip(plan["phases"], template.phases, strict=True):
            assert phase["name"] == source.name
            key = (template.id, source.phase_type)
            expected.append(source.description if key in use_description else source.name)
        page = (SITE / "programmes" / slug / "index.html").read_text("utf-8")
        table = page.split('class="phase-table">', 1)[1].split("</table>", 1)[0]
        assert [unescape(name) for name in re.findall(r"<tr><td>([^<]+)</td>", table)] == expected


def test_afternoon_copy_distinguishes_speed_from_length() -> None:
    """Check the two rankings independently against all published phases."""

    plans = phase_plans()
    key = "afternoon-energy-recharge"
    durations = {k: sum(p["duration_minutes"] for p in v["phases"]) for k, v in plans.items()}
    fastest = max(p["beat_hz"] for plan in plans.values() for p in plan["phases"])
    assert durations[key] == 12 > min(durations.values()) == 10
    assert plans[key]["phases"][1]["beat_hz"] == fastest == 18
    description = OFFER_COPY[key].suited_to.lower()
    assert "fastest beat" in description and "shortest" not in description


def test_theta_descriptions_separate_session_and_main_phase_lengths() -> None:
    """Distinguish a shared maximum from the duration of each complete recording."""

    plans = phase_plans()
    tone = "528-hz-cellular-healing"
    pain = "natural-pain-relief"
    assert [p["duration_minutes"] for p in plans[tone]["phases"]] == [5, 25, 5]
    assert [p["duration_minutes"] for p in plans[pain]["phases"]] == [5, 15, 5]
    assert sum(p["duration_minutes"] == 25 for v in plans.values() for p in v["phases"]) > 1
    assert "among the longest" in OFFER_COPY[tone].phase_plan
    assert "thirty-five-minute" in OFFER_COPY[tone].suited_to
    assert "fifteen minutes" in OFFER_COPY[pain].not_claimed
    assert "lowest carrier" not in OFFER_COPY[pain].not_claimed


def test_home_preview_describes_the_separate_render_and_its_source_phase() -> None:
    """Match the homepage player to the published file and the programme timeline."""

    home = (SITE / "index.html").read_text("utf-8")
    previews = json.loads((PLANS_PATH.parent / "offer_previews.json").read_text("utf-8"))
    preview = next(p for p in previews["previews"] if p["slug"] == "instant-calm")
    phases = phase_plans()[preview["slug"]]["phases"]
    main = next(p for p in phases if p["role"] == "main")
    assert preview["phase_starts_at_minute"] == main["starts_at_minute"]
    assert preview["beat_hz"] == main["beat_hz"]
    assert preview["carrier_hz"] == main["carrier_hz"]
    demo = re.search(r'<p class="prebuilt-preview">[^<]*(<button [^>]+>)', home)
    assert demo is not None
    trigger = demo[1]
    assert preview["file"] in trigger
    assert "rendered separately" in trigger and "Exact excerpt" not in trigger
    assert f"{sum(p['duration_minutes'] for p in phases)}-minute" in trigger
    assert f"starts {main['starts_at_minute']:g} minutes in" in trigger
    assert f"Carrier {main['carrier_hz']:g} Hz, beat {main['beat_hz']:g} Hz" in trigger


def test_visual_copy_distinguishes_the_preview_from_the_profile_and_audio() -> None:
    """Compare the explanation to the effective rates on the actual player controls."""

    home = (SITE / "index.html").read_text("utf-8")
    labels = re.findall(r'data-preview-profile="[^"]+">([^<]+)</button>', home)
    assert len(labels) == 8
    assert all("Hz preview" in label for label in labels)
    assert any("(40 Hz)" in label and "2.5 Hz preview" in label for label in labels)
    topic = (SITE / "visual/index.html").read_text("utf-8")
    assert "central area" in topic and "effective rate" in topic
    assert "Full-field flashing profiles" not in topic
    assert "audio beat does not establish" in BAND_NOTES["delta"]
    assert "visual rate separately" in BAND_NOTES["beta"]


def pages_with_a_preview_control() -> list[Path]:
    """Return every published page offering a preview."""

    return sorted(p for p in SITE.rglob("*.html") if "preview-trigger" in p.read_text("utf-8"))


def test_every_page_that_offers_a_preview_carries_the_whole_player() -> None:
    """The bug this pins: a button wired to nothing, on fifteen pages.

    All fifteen offer pages shipped a "Hear the main phase" button while the
    panel, the audio element, the script and the stylesheet lived only on the
    landing page. ``preview.js`` returns immediately when the panel is absent, so
    the control was present, enabled, and inert — the failure looks like nothing
    at all happening, which is the hardest kind to notice.
    """

    pages = pages_with_a_preview_control()
    assert len(pages) >= 16, "the landing page and every offer page"
    for page in pages:
        markup = page.read_text(encoding="utf-8")
        relative = page.relative_to(SITE)
        for part in (
            'id="preview-dialog"',
            'id="preview-audio"',
            'id="preview-canvas"',
            'id="preview-close"',
            "js/preview.js",
            "css/preview.css",
        ):
            assert part in markup, f"{relative} offers a preview without {part}"


def test_no_audio_is_published_from_the_site_tree() -> None:
    """Audio is a build output on the media host, not a file in this repository.

    Fifteen excerpts are 17.2 MB that git would keep for ever, in a repository
    that is private by default and where large-file storage is billed.
    """

    assert not list(SITE.rglob("*.mp3"))
    assert not list(SITE.rglob("*.wav"))


def test_every_preview_is_loaded_from_the_media_host() -> None:
    for page in pages_with_a_preview_control():
        for src in re.findall(r'data-preview-src="([^"]+)"', page.read_text("utf-8")):
            assert src.startswith(f"{MEDIA_ORIGIN}/media/preview/"), f"{page.name}: {src}"


def test_the_cross_origin_load_is_permitted_and_readable() -> None:
    """Three things together, or the player fails in one of two quiet ways.

    Without ``media-src`` the browser blocks the excerpt and shows nothing.
    Without ``crossorigin`` the excerpt plays and every visualisation goes flat,
    because a cross-origin media element taints the Web Audio node the analysers
    read from — the audible half works and the visible half silently does not.
    """

    for page in pages_with_a_preview_control():
        markup = page.read_text(encoding="utf-8")
        assert f"media-src 'self' {MEDIA_ORIGIN}" in markup, page.name
        assert 'id="preview-audio" controls preload="none" crossorigin="anonymous"' in markup


def test_the_hand_authored_landing_panel_matches_the_generated_one() -> None:
    """Authored in two places, so bind them rather than hoping."""

    from tools.public_site_shell import PREVIEW_DIALOG

    assert PREVIEW_DIALOG in (SITE / "index.html").read_text(encoding="utf-8")


# --- honest, and not arguing the reader out of the purchase -------------------

#: Phrasings that talk a reader out of the thing the page exists to offer.
#:
#: Every boundary on these pages is load-bearing and none of them is softened —
#: the medical refusals, the evidence record, the names called names. What is
#: removed is the *stance*. A refusal says what the thing is not and stops; it
#: does not advise against the purchase, defer it, send the reader to a different
#: programme first, or treat selling as something to apologise for.
#:
#: Four kinds were found across the fifteen offers, and all four are regressions
#: waiting to happen because each one felt like honesty when it was written.
SELF_DEFEATING = (
    # Advising against the purchase outright.
    r"we would rather you",
    r"than bought this",
    r"rather than buying",
    r"than sell it to you",
    r"do not buy",
    r"not the thing to reach for",
    # Sending the reader somewhere else before letting them buy this.
    r"before you buy",
    r"most want you to read",
    r"try the \w+ session first",
    r"start with the \w+[- ]minute session",
    r"good second programme",
    # Claiming, in the negative direction, more than we can know.
    r"it will not put you",
    r"not something we can affect",
    # Withholding, or apologising for our own evidence with a double negative.
    r"tell you in advance",
    r"least thin",
    r"the wrong tool",
    r"the honest way to buy",
)


@pytest.mark.parametrize("slug", sorted(OFFER_COPY))
def test_no_refusal_argues_the_reader_out_of_the_purchase(slug: str) -> None:
    copy = OFFER_COPY[slug]
    for field in TEXT_FIELDS:
        body = str(getattr(copy, field)).lower()
        for phrase in SELF_DEFEATING:
            assert not re.search(phrase, body), f"{slug}.{field}: {phrase!r}"


def test_the_sleep_programme_still_points_at_a_clinician() -> None:
    """Removing the discouragement must not remove the signpost with it."""

    refusal = OFFER_COPY["deep-sleep-induction"].not_claimed.lower()
    assert "not a treatment for insomnia" in refusal
    assert "clinician" in refusal


def test_the_shared_statements_are_not_self_defeating_either() -> None:
    """The band notes and the offer notice appear on every page, so they carry
    further than any single programme's copy does."""

    from tools.public_offer_content import (
        BAND_NOTES,
        CARRIER_PRINCIPLE,
        OFFER_STATE_NOTICE,
        PHASE_SHAPE_PRINCIPLE,
    )

    shared = [CARRIER_PRINCIPLE, PHASE_SHAPE_PRINCIPLE, OFFER_STATE_NOTICE, *BAND_NOTES.values()]
    for statement in shared:
        for phrase in SELF_DEFEATING:
            assert not re.search(phrase, statement.lower()), f"{phrase!r} in {statement[:60]!r}"


@pytest.mark.parametrize("slug", sorted(OFFER_COPY))
def test_every_programme_says_what_it_is_and_not_only_what_it_is_not(slug: str) -> None:
    """A refusal that never turns the corner leaves the page with no offer in it.

    Each ``not_claimed`` states a boundary — that is its job. It also has to say
    what the reader would actually be getting, or the page ends on the absence.
    """

    refusal = OFFER_COPY[slug].not_claimed
    negations = re.compile(r"\b(not|no|nothing|never|neither|nor|none)\b")
    sentences = [part.strip() for part in re.split(r"(?<=[.!?]) ", refusal) if part.strip()]
    assert len(sentences) >= 2, f"{slug}: a refusal with one sentence cannot also affirm"
    affirmative = [part for part in sentences if not negations.search(part.lower())]
    assert affirmative, f"{slug}: every sentence in the refusal is a negation"
