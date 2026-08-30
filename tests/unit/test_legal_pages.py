# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sale terms and statutory rights notice tests
"""That a draft cannot be published, and that what it promises matches the files.

The two pages the checkout depends on are drafts: they carry facts only the owner
holds — the registered seller, the governing law — and a page that states a
placeholder as though it were a fact is worse than an absent page, because a
buyer reads it as a statement. These pin the holding mechanism and the parts of
the text that are load-bearing rather than editorial.
"""

from __future__ import annotations

from pathlib import Path

from tools.public_topic_content import (
    OWNER_PLACEHOLDER,
    STATUTORY_RIGHTS,
    STATUTORY_RIGHTS_NOTICE_VERSION,
    TERMS,
    TERMS_VERSION,
    TOPIC_PAGES,
    Row,
    Section,
)
from tools.public_topic_site import held_as_draft, render

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs/site"


def text_of(page: object) -> str:
    """Return every authored string on a page, joined."""

    parts: list[str] = [page.heading, page.lede, page.boundary]  # type: ignore[attr-defined]
    for section in page.sections:  # type: ignore[attr-defined]
        parts.append(section.heading)
        parts.extend(section.paragraphs)
        parts.extend(section.bullets)
        for row in section.rows:
            parts.append(f"{row.term}: {row.detail}")
    return "\n".join(parts)


# --- a draft must not reach the web ------------------------------------------


def test_both_pages_are_registered_and_no_longer_held() -> None:
    """The owner supplied every fact on 2026-08-30, so the markers are gone."""

    assert TERMS in TOPIC_PAGES and STATUTORY_RIGHTS in TOPIC_PAGES
    assert not held_as_draft(TERMS)
    assert not held_as_draft(STATUTORY_RIGHTS)


def test_both_pages_are_published() -> None:
    assert (SITE / "terms-of-sale/index.html").is_file()
    assert (SITE / "statutory-rights/index.html").is_file()


def test_the_holding_mechanism_still_works_on_a_page_that_needs_it() -> None:
    """Tested on a synthetic page rather than by keeping a real one unfinished.

    The guard is the reason a half-written legal page cannot reach the web, so it
    has to stay under test after the pages that motivated it are complete.
    """

    from dataclasses import replace

    unfinished = replace(
        TERMS,
        sections=(
            Section(heading="Seller", rows=(Row("Name", f"{OWNER_PLACEHOLDER} name]]"),)),
            Section(heading="Anything else", paragraphs=("The renderer wants two.",)),
        ),
    )
    assert held_as_draft(unfinished)
    assert not held_as_draft(TERMS)


def test_no_published_page_carries_an_unresolved_placeholder() -> None:
    for path in SITE.rglob("*.html"):
        assert OWNER_PLACEHOLDER not in path.read_text(encoding="utf-8"), path.name


def test_no_page_is_held() -> None:
    """Or the mechanism would hold everything and nothing would ever publish."""

    assert not any(held_as_draft(page) for page in TOPIC_PAGES)


# --- the parts of the text that carry weight ---------------------------------


def test_the_notice_states_both_things_the_waiver_requires() -> None:
    """A waiver is valid only on prior express consent AND an acknowledgement.

    The checkout encodes exactly those two as ``Literal[True]``. If the notice
    they point at states only one, the buyer has agreed to something that was
    never explained.
    """

    body = text_of(STATUTORY_RIGHTS).lower()
    assert "immediate delivery" in body
    assert "fourteen days" in body or "fourteen-day" in body
    assert "ends once the download begins" in body or "ends the fourteen days" in body


def test_the_notice_says_what_is_not_given_up() -> None:
    """A notice listing only losses reads as a waiver of everything."""

    body = text_of(STATUTORY_RIGHTS).lower()
    assert "has to work" in body
    assert "remedy" in body


def test_the_notice_admits_the_waiver_is_unavoidable_and_says_what_replaces_it() -> None:
    """Every purchase is delivered at once, so the waiver is part of every purchase.

    The page says that rather than implying a choice the checkout does not offer,
    and then states the thing offered in its place — a refund conditioned on a
    fact we can check rather than on how convincing the buyer is.
    """

    body = text_of(STATUTORY_RIGHTS).lower()
    assert "no way to buy here without accepting immediate delivery" in body
    assert "thirty days" in body
    assert "not downloaded" in body or "have not downloaded" in body


def test_the_refund_condition_is_checkable_rather_than_a_judgement() -> None:
    """A goodwill policy that turns on a story invites an argument every time."""

    body = text_of(STATUTORY_RIGHTS).lower()
    assert "whether a file was fetched is a fact we can check" in body or (
        "we can check" in body and "fetched" in body
    )


def test_the_seller_and_the_seller_of_record_are_distinguished() -> None:
    """Polar answers for the money, we answer for the files. Both are named."""

    terms = text_of(TERMS)
    assert "Einzelunternehmen" in terms
    assert "CH-9437 Marbach SG" in terms
    assert "Seller of record" in terms
    assert "not registered for value-added tax" in terms


def test_choosing_swiss_law_does_not_purport_to_remove_home_protections() -> None:
    """A clause that tried to would simply be void, and would read as a trap."""

    terms = text_of(TERMS).lower()
    assert "swiss law" in terms
    assert "mandatory consumer protections of your own country" in terms


def test_the_terms_name_the_seller_the_provider_and_the_delivery() -> None:
    body = text_of(TERMS)
    assert "Polar" in body
    assert "never see your card details" in body
    assert "protoscience@anulum.li" in body


def test_the_terms_do_not_claim_to_reduce_statutory_rights() -> None:
    body = text_of(TERMS).lower() + TERMS.boundary.lower()
    assert "do not reduce any right the law gives you" in body
    assert "does not reduce a statutory" in body or "the law wins" in body


def test_both_versions_are_declared_and_marked_as_drafts() -> None:
    """A live control must never post a draft version, so make it visible."""

    assert TERMS_VERSION.endswith("-draft")
    assert STATUTORY_RIGHTS_NOTICE_VERSION.endswith("-draft")
    assert TERMS_VERSION in text_of(TERMS)
    assert STATUTORY_RIGHTS_NOTICE_VERSION in text_of(STATUTORY_RIGHTS)


def test_the_sale_terms_are_distinct_from_the_platform_terms_of_service() -> None:
    """Two different documents, and the slug used to collide with the older one.

    ``/terms.html`` is the Terms of Service for the application and accounts,
    hand-maintained since June. This page is the Terms of Sale for buying a file.
    They were briefly both reachable as "terms", which is the kind of thing a
    buyer resolves by picking the wrong one.
    """

    assert TERMS.slug == "terms-of-sale"
    assert (SITE / "terms.html").is_file(), "the platform terms still exist separately"
    assert any(href == "/terms.html" for href, _ in TERMS.related)


def test_each_page_points_at_the_other_and_at_the_licence() -> None:
    """Three documents govern one purchase; a buyer should reach all three."""

    assert any(href == "/statutory-rights/" for href, _ in TERMS.related)
    assert any(href == "/licence/" for href, _ in TERMS.related)
    assert any(href == "/terms-of-sale/" for href, _ in STATUTORY_RIGHTS.related)


# --- and the licence page describes the file we actually ship -----------------


def test_the_licence_page_no_longer_promises_per_copy_marking() -> None:
    """Copies are not marked, decided 2026-08-30. The page said they were.

    A delivered file carries no ``FLUCTARA_COPY`` field, so the old text —
    "make each delivered copy tell us which order it came from" — described a
    capability that was chosen against.
    """

    licence = (SITE / "licence/index.html").read_text(encoding="utf-8")
    assert "which order it came from" not in licence
    assert "do not mark copies individually" in licence
    assert "identical to everybody" in licence.lower() or "byte for byte" in licence


def test_both_pages_render_without_a_marker_left_in_them() -> None:
    """What is published has to be a statement, not a form with blanks."""

    for page in (TERMS, STATUTORY_RIGHTS):
        markup = render(page)
        assert markup.startswith("<!DOCTYPE html>")
        assert OWNER_PLACEHOLDER not in markup
