# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Site Text and Data Mining Reservation Tests
"""The public site states its TDM reservation in robots, well-known file and every page."""

from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from tools.public_seo_site import (
    AI_TRAINING_CRAWLERS,
    AI_USAGE_PREFERENCES,
    ROBOTS,
    TDMREP,
    TDMREP_PATH,
    SEOError,
    build,
    render_atom_feed,
    self_test,
    validate,
)

SITE = Path(__file__).parents[2] / "docs/site"


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """A writable copy of the committed public site."""

    copy = tmp_path / "site"
    shutil.copytree(SITE, copy)
    return copy


def _sitemap_addresses() -> list[str]:
    """The addresses of the committed sitemap, sorted, with any repetition kept."""

    sitemap = ET.fromstring((SITE / "sitemap.xml").read_text(encoding="utf-8"))
    locations = sitemap.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
    return sorted(location.text or "" for location in locations)


def test_committed_site_carries_the_reservation_everywhere() -> None:
    """The committed tree validates, including robots, tdmrep.json and page metadata."""

    records = validate(SITE)
    addresses = [record.canonical for record in records if record.indexable and record.canonical]
    assert sorted(addresses) == _sitemap_addresses()
    assert (SITE / TDMREP_PATH).read_text(encoding="utf-8") == TDMREP
    robots = (SITE / "robots.txt").read_text(encoding="utf-8")
    assert robots == ROBOTS
    for name in AI_TRAINING_CRAWLERS + AI_USAGE_PREFERENCES:
        assert f"User-agent: {name}\nDisallow: /\n" in robots
    assert "User-agent: __usage_ai-training\nDisallow: /\n" in robots
    assert robots.startswith("User-agent: *\nAllow: /\nDisallow: /data/\n")


def test_search_and_fetch_agents_stay_allowed() -> None:
    """Only training crawlers get their own group; search and fetch agents fall under *."""

    lowered = {name.lower() for name in AI_TRAINING_CRAWLERS}
    assert len(lowered) == len(AI_TRAINING_CRAWLERS)
    for agent in (
        "Googlebot",
        "Bingbot",
        "Applebot",
        "OAI-SearchBot",
        "ChatGPT-User",
        "Claude-SearchBot",
        "Claude-User",
        "Perplexity-User",
        "DuckAssistBot",
    ):
        assert agent.lower() not in lowered


def test_build_restores_the_reservation_file(site: Path) -> None:
    """A missing well-known file is refused, and build writes it back exactly."""

    (site / TDMREP_PATH).unlink()
    with pytest.raises(SEOError, match="tdmrep.json must serve the exact TDM reservation"):
        validate(site)
    build(site)
    assert (site / TDMREP_PATH).read_text(encoding="utf-8") == TDMREP
    validate(site)


@pytest.mark.parametrize("page", ["404.html", "terms.html", "programmes/instant-calm/index.html"])
def test_every_page_kind_needs_the_meta(site: Path, page: str) -> None:
    """Indexable, draft and error pages all refuse to validate without the meta."""

    path = site / page
    content = path.read_text(encoding="utf-8")
    path.write_text(content.replace('<meta name="tdm-reservation" content="1">', ""), "utf-8")
    with pytest.raises(SEOError, match=f"{page}: expected one tdm-reservation meta"):
        validate(site)


def test_self_test_includes_the_reservation_controls() -> None:
    """The tool's own negative controls, including TDM and Atom feed drift, all fire."""

    assert self_test(SITE) == 21


def test_atom_feed_emits_published_evidence_and_rejects_drift(site: Path) -> None:
    """Published evidence entries render as valid Atom 1.0 XML and drift fails closed."""

    feed_path = site / "feed.xml"
    root = ET.fromstring(feed_path.read_text(encoding="utf-8"))
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    assert root.tag == "{http://www.w3.org/2005/Atom}feed"
    entries = root.findall("atom:entry", ns)
    ids = [entry.findtext("atom:id", namespaces=ns) for entry in entries]
    assert ids == [
        "https://fluctara.com/evidence/binaural-beats-cognitive-outcomes/",
        "https://fluctara.com/evidence/binaural-beats-procedural-anxiety/",
    ]
    assert all(
        entry.findtext("atom:updated", namespaces=ns) == "2026-08-29T00:00:00Z" for entry in entries
    )

    feed_path.unlink()
    with pytest.raises(SEOError, match="feed.xml differs from the governed Atom feed"):
        validate(site)
    build(site)
    validate(site)


def test_atom_feed_includes_only_approved_reliability_and_published_claims(site: Path) -> None:
    """Draft evidence claims stay out; approved reliability records enter newest-first."""

    evidence_path = site / "data/public_evidence.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence["claims"].append(
        {
            "slug": "draft-claim",
            "title": "Draft Claim",
            "summary": "Must never appear in the public feed.",
            "publication_status": "draft",
            "reviewed_at": "2026-11-22T12:00:00Z",
        }
    )
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")

    reliability_path = site / "data/public_reliability.json"
    reliability = json.loads(reliability_path.read_text(encoding="utf-8"))
    reliability["publication_state"] = "approved"
    reliability["records"] = [
        {
            "slug": "ebu-r128-check",
            "title": "EBU R128 loudness check",
            "summary": "Measured loudness vectors matched.",
            "reviewed_at": "2026-11-22T18:00:00+00:00",
        }
    ]
    reliability_path.write_text(json.dumps(reliability), encoding="utf-8")

    root = ET.fromstring(render_atom_feed(site))
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    ids = [entry.findtext("atom:id", namespaces=ns) for entry in root.findall("atom:entry", ns)]
    assert ids[0] == "https://fluctara.com/reliability/#record-ebu-r128-check"
    assert root.findtext("atom:updated", namespaces=ns) == "2026-11-22T18:00:00Z"
    assert not any("draft-claim" in (entry_id or "") for entry_id in ids)


def test_atom_feed_refuses_to_invent_a_timestamp(tmp_path: Path) -> None:
    """When no manifest carries an entry or generated_at timestamp, fail closed."""

    with pytest.raises(SEOError, match="cannot derive deterministic Atom feed timestamp"):
        render_atom_feed(tmp_path)

    data = tmp_path / "data"
    data.mkdir()
    (data / "public_evidence.json").write_text('{"claims": []}', encoding="utf-8")
    (data / "public_reliability.json").write_text(
        '{"publication_state": "disabled", "records": []}', encoding="utf-8"
    )
    with pytest.raises(SEOError, match="cannot derive deterministic Atom feed timestamp"):
        render_atom_feed(tmp_path)


def test_every_indexable_route_advertises_atom_feed_autodiscovery() -> None:
    """Every indexable HTML route exposes the Atom 1.0 auto-discovery link in its head."""

    expected = (
        '<link rel="alternate" type="application/atom+xml" '
        'title="Fluctara Updates" href="https://fluctara.com/feed.xml">'
    )
    records = validate(SITE)
    indexable = [record for record in records if record.indexable]
    addresses = [record.canonical for record in indexable if record.canonical]
    assert sorted(addresses) == _sitemap_addresses()
    for record in indexable:
        html = (SITE / record.relative).read_text(encoding="utf-8")
        assert expected in html, f"{record.relative} missing Atom autodiscovery link"
