# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public commercial explanation contracts
"""Keep rendered commercial explanations consistent with purchase policy."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from tools.public_topic_content import LENGTH_BANDS, PRICE_TAX_NOTE, TOPIC_PAGES
from tools.public_topic_site import check, render

from fluctara.commerce.purchase_policy import purchase_access_ends
from fluctara.platform.membership import Tier, get_limits, get_tier_info

SITE = Path(__file__).resolve().parents[2] / "docs/site"


def test_the_committed_pages_match_their_source() -> None:
    """A page edited by hand would lose the edit when the pages are next rendered."""
    assert check(SITE) == []


def test_membership_copy_matches_explicit_unlimited_policy() -> None:
    """Bind the advertised personal-plan allowances to the canonical limits."""
    page = next(page for page in TOPIC_PAGES if page.slug == "pricing")
    section = next(
        section
        for section in page.sections
        if section.heading == "Membership is a different thing entirely"
    )
    free, premium, pro, _enterprise = section.rows
    assert get_limits(Tier.FREE).sessions_per_week == 3
    assert "Three sessions a week" in free.detail
    assert get_limits(Tier.PREMIUM).sessions_per_week is None
    assert get_limits(Tier.PREMIUM).max_duration_min == 60
    assert "Unlimited sessions up to 60 minutes" in premium.detail
    assert get_limits(Tier.PRO).sessions_per_week is None
    assert get_limits(Tier.PRO).device_integrations is None
    assert get_limits(Tier.PRO).history_days is None
    assert get_limits(Tier.PRO).max_duration_min == 120
    assert "Unlimited sessions up to 120 minutes" in pro.detail
    assert "unlimited device integrations" in pro.detail
    assert "unlimited history" in pro.detail


def test_membership_prices_match_the_application_catalogue() -> None:
    """Keep bare-Python public copy bound to the application's price contract."""
    page = next(page for page in TOPIC_PAGES if page.slug == "pricing")
    html = render(page)
    for tier in get_tier_info():
        if tier["monthly"]:
            currency = tier["currency"].upper()
            assert (
                f"{tier['tier'].title()} — {tier['monthly']:.2f} {currency} a month, "
                f"or {tier['yearly']:.2f} {currency} a year"
            ) in html
    terms = (SITE / "terms.html").read_text(encoding="utf-8")
    assert "limited sessions per month" not in terms
    assert "See the application's membership page for the current plan limits" in terms


def test_pricing_describes_access_expiry_not_master_deletion() -> None:
    """Match the real access boundary without promising deletion of shared files."""
    page = next(page for page in TOPIC_PAGES if page.slug == "pricing")
    html = render(page)
    activation = datetime(2026, 9, 5, tzinfo=UTC)
    assert purchase_access_ends(activation) - activation == timedelta(days=90)
    assert "Purchase access lasts ninety days" in html
    assert "master is retained, not deleted when your access ends" in html
    assert "then deleted" not in html
    assert "preview alone does not mean it is on sale" in html
    assert "Nothing on this page is for sale yet" not in html
    assert html == (SITE / "pricing/index.html").read_text(encoding="utf-8")


def test_licence_does_not_attribute_identical_bytes_to_an_order() -> None:
    """Do not promise individual tracing when the published contract excludes it."""
    page = next(page for page in TOPIC_PAGES if page.slug == "licence")
    html = render(page)
    assert "We do not mark copies individually" in html
    assert "the uploaded file alone does not identify a buyer or an order" in html
    assert "the reference tells us which order" not in html
    assert html == (SITE / "licence/index.html").read_text(encoding="utf-8")


def test_public_entrypoints_do_not_offer_unavailable_custom_downloads() -> None:
    """Keep overview copy conditional on actual programme purchase controls."""
    home = (SITE / "index.html").read_text(encoding="utf-8")
    programmes = (SITE / "programmes/index.html").read_text(encoding="utf-8")
    assert "Preview listings are not offers for sale" in home
    assert "each programme page shows whether" in programmes
    assert "Custom duration and beat choices belong to the application" in programmes
    assert "three euro more" not in programmes


def test_pricing_and_faq_show_vat_note_beside_every_listed_price() -> None:
    """Keep EU/EEA VAT disclosure beside every listed price on pricing, FAQ, and landing."""
    pricing_page = next(page for page in TOPIC_PAGES if page.slug == "pricing")
    pricing_html = render(pricing_page)
    for band in LENGTH_BANDS:
        assert f"{band.audio_price} ({PRICE_TAX_NOTE})" in pricing_html
        assert f"{band.video_price} ({PRICE_TAX_NOTE})" in pricing_html
    assert f"9.99 CHF a month, or 99.99 CHF a year ({PRICE_TAX_NOTE})" in pricing_html
    assert f"19.99 CHF a month, or 199.99 CHF a year ({PRICE_TAX_NOTE})" in pricing_html
    assert pricing_html == (SITE / "pricing/index.html").read_text(encoding="utf-8")

    faq_page = next(page for page in TOPIC_PAGES if page.slug == "faq")
    faq_html = render(faq_page)
    assert f"4 to 18 EUR, {PRICE_TAX_NOTE}" in faq_html
    assert faq_html == (SITE / "faq/index.html").read_text(encoding="utf-8")

    home = (SITE / "index.html").read_text(encoding="utf-8")
    assert home.lower().count(PRICE_TAX_NOTE.lower()) >= 4


def test_collective_sessions_and_privacy_copy_match_shipped_rules() -> None:
    """Keep public sessions, data-and-privacy, and policy pages aligned with collective rooms."""
    sessions_page = next(page for page in TOPIC_PAGES if page.slug == "sessions")
    sessions_html = render(sessions_page)
    assert "Collective listening rooms" in sessions_html
    assert "collective listening rooms (Listen together)" in sessions_html
    assert "private by default" in sessions_html
    assert "at least three consenting members" in sessions_html
    assert sessions_html == (SITE / "sessions/index.html").read_text(encoding="utf-8")

    data_page = next(page for page in TOPIC_PAGES if page.slug == "data-and-privacy")
    data_html = render(data_page)
    assert "Collective rooms stay private by default" in data_html
    assert "until their host deletes the room" in data_html
    assert "remove their own seat by leaving" in data_html
    assert "only to the writer and — when shared with the host or room — the room host" in data_html
    assert "last ten 30-second ticks (five minutes)" in data_html
    assert "clears your room EVS scores, EVS sharing scope, and five-minute window" in data_html
    assert data_html == (SITE / "data-and-privacy/index.html").read_text(encoding="utf-8")

    policy_html = (SITE / "privacy-policy.html").read_text(encoding="utf-8")
    assert "Last updated: 31 December 2026" in policy_html
    # RET-CONSENT-PROOF: the policy names what the kept consent proof holds and for how long.
    assert "a minimised proof of each decision is kept for three years" in policy_html
    assert "no e-mail address, IP address, browser details or other content" in policy_html
    # Every provider that an operator can switch on is named before anybody links an account.
    for provider in ("Google Health", "Oura", "WHOOP", "Withings", "Polar"):
        assert provider in policy_html
    assert "Readings imported before stay until you erase them" in policy_html
    assert "encrypts the records of its health, clinical, sleep and session-analysis" in policy_html
    assert "account erasure does not remove them" in policy_html
    assert "fluctara-sensory-figure" in policy_html
    assert "Collective listening rooms" in policy_html
    assert "defaults to private" in policy_html
    assert "last ten 30-second ticks — five minutes" in policy_html
    assert "kept until their host deletes the room" in policy_html
    assert (
        "clears your EVS scores, EVS sharing choice, and five-minute synchrony score window"
        in policy_html
    )
    assert "remove their own seat from a room by leaving it" in policy_html
    assert (
        "only to the writer and — when shared with the host or room — the room host" in policy_html
    )
    assert "pseudonymised operator-run research records" in policy_html


def test_safety_page_documents_somatic_tactile_and_webhid_contraindications() -> None:
    """Keep /safety/ aligned with the app's 4-item somatic screen and safe-zero bounds."""
    safety_page = next(page for page in TOPIC_PAGES if page.slug == "safety")
    safety_html = render(safety_page)
    assert "Somatic tactile and haptic output" in safety_html
    assert "No cardiac pacemaker, implanted cardioverter-defibrillator (ICD)" in safety_html
    assert "No acute venous thrombosis or thrombophlebitis." in safety_html
    assert "Not pregnant while using body-worn vibration" in safety_html
    assert "Intact skin at the transducer or controller contact site" in safety_html
    assert (
        "Tactile output goes only to its own channel pair on a multichannel interface "
        "(Channels 3–4 by default) or to a separately chosen audio output, and never to "
        "the pair that carries your headphones (Channels 1–2 by default)." in safety_html
    )
    assert (
        "Transducer and controller output is capped at −12 dBFS. The transducer stem fades "
        "in and out over 12 ms, and controller pulses follow a smooth raised-cosine envelope."
        in safety_html
    )
    assert (
        "The transducer stem stops when the session pauses or stops or when you leave the "
        "page, and mutes when tactile output is turned off or the page is hidden. A paired "
        "controller is sent a neutral safe-zero command when the session pauses or stops, "
        "when tactile output is turned off, when the window loses focus, or when the page "
        "is hidden or closed." in safety_html
    )
    assert 'href="/sensory/"' in safety_html
    assert safety_html == (SITE / "safety/index.html").read_text(encoding="utf-8")
