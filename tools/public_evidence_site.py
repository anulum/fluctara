# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fail-closed public evidence page generator
# ruff: noqa: E501
"""Build and validate public Evidence Lens pages from exact owner-reviewed truth."""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:  # pragma: no cover - direct script execution
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.public_structured_data import render_block

MARKER = "<!-- generated-by: fluctara-public-evidence-v1 -->"
SCHEMA_ID = "fluctara.public-evidence-publication.v1"
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PROGRAMME_URL = re.compile(r"^/programmes/[a-z0-9]+(?:-[a-z0-9]+)*/$")
PRIVATE_VALUE = re.compile(
    r"subject:[0-9a-f]{32}|(?:^|[\s'\"])(?:/home/|/media/|docs/internal/|tests/fixtures/|src/)",
    re.IGNORECASE,
)
TOP_KEYS = {
    "schema_id",
    "publication_state",
    "generated_at",
    "projection_sha256",
    "claims",
}
CLAIM_KEYS = {
    "claim_id",
    "slug",
    "title",
    "summary",
    "publication_status",
    "claim_state",
    "evidence_level",
    "evidence_type",
    "population_or_setup",
    "result",
    "uncertainty",
    "limitations",
    "evidence_references",
    "source_graph_revision_digest",
    "source_claim_state_digest",
    "source_state",
    "corrections",
    "related_programme_url",
    "claim_owner",
    "reviewed_at",
    "expires_at",
    "owner_approved",
    "causal_conclusion",
    "public_data_class",
    "locale",
}
SOURCE_STATE_KEYS = {
    "missing_evidence",
    "withdrawn_evidence",
    "contradictory_evidence",
}
CORRECTION_KEYS = {"corrected_at", "summary", "supersedes_digest"}
CLAIM_STATES = {
    "verified_factual",
    "implemented_only",
    "qualified_limited",
    "hypothesis_nonclinical",
    "cultural_nonclinical",
    "stale",
    "unsupported",
    "mixed_net_impression",
    "prohibited",
}
EVIDENCE_LEVELS = {
    "none",
    "source_inspection",
    "automated_test",
    "internal_benchmark",
    "replay_or_public_dataset",
    "human_observational",
    "human_interventional",
    "external_replication",
    "regulatory_authorization",
}
PUBLICATION_STATUSES = {"published", "missing", "withdrawn", "corrected", "conflicting"}
UNSAFE_STATES = {"stale", "unsupported", "mixed_net_impression", "prohibited"}


class PublicationError(ValueError):
    """Raised when public evidence authority or generated output is invalid."""


@dataclass(frozen=True)
class EvidenceInputs:
    """Validated public evidence projection and evaluation time."""

    publication: dict[str, Any]
    at: datetime


def load_json(path: Path) -> dict[str, Any]:
    """Load one JSON object from disk."""

    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise PublicationError(f"{path}: root must be an object")
    return value


def parse_time(value: Any, field: str) -> datetime:
    """Parse one timezone-aware ISO date-time."""

    if not isinstance(value, str):
        raise PublicationError(f"{field}: expected ISO date-time string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise PublicationError(f"{field}: invalid ISO date-time") from error
    if parsed.tzinfo is None:
        raise PublicationError(f"{field}: timezone is required")
    return parsed.astimezone(UTC)


def require_keys(value: dict[str, Any], expected: set[str], field: str) -> None:
    """Require an exact closed object key set."""

    missing = sorted(expected - set(value))
    extra = sorted(set(value) - expected)
    if missing or extra:
        raise PublicationError(f"{field}: missing={missing}, extra={extra}")


def require_string(value: Any, field: str, *, maximum: int) -> str:
    """Return one bounded non-empty string."""

    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise PublicationError(f"{field}: expected non-empty string up to {maximum} chars")
    return value.strip()


def require_digest(value: Any, field: str) -> str:
    """Return one prefixed lowercase SHA-256 digest."""

    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise PublicationError(f"{field}: expected sha256:<lowercase digest>")
    return value


def projection_digest(publication: dict[str, Any]) -> str:
    """Hash canonical projection content without its self-referential digest."""

    payload = copy.deepcopy(publication)
    payload.pop("projection_sha256", None)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode()).hexdigest()}"


def validate_text_list(value: Any, field: str, *, maximum_items: int) -> list[str]:
    """Validate a non-empty unique list of bounded public text values."""

    if not isinstance(value, list) or not 1 <= len(value) <= maximum_items:
        raise PublicationError(f"{field}: expected 1..{maximum_items} entries")
    values = [
        require_string(item, f"{field}[{index}]", maximum=500) for index, item in enumerate(value)
    ]
    if len(set(values)) != len(values):
        raise PublicationError(f"{field}: duplicate entries are forbidden")
    return values


def validate_claim(claim: dict[str, Any], field: str, at: datetime) -> None:
    """Validate one exact reviewed public claim projection."""

    require_keys(claim, CLAIM_KEYS, field)
    claim_id = require_string(claim.get("claim_id"), f"{field}.claim_id", maximum=128)
    slug = require_string(claim.get("slug"), f"{field}.slug", maximum=96)
    if not SLUG.fullmatch(slug):
        raise PublicationError(f"{field}.slug: invalid")
    require_string(claim.get("title"), f"{field}.title", maximum=160)
    require_string(claim.get("summary"), f"{field}.summary", maximum=500)
    require_string(claim.get("evidence_type"), f"{field}.evidence_type", maximum=500)
    require_string(claim.get("population_or_setup"), f"{field}.population_or_setup", maximum=2000)
    require_string(claim.get("result"), f"{field}.result", maximum=2000)
    require_string(claim.get("uncertainty"), f"{field}.uncertainty", maximum=2000)
    require_string(claim.get("claim_owner"), f"{field}.claim_owner", maximum=256)
    require_digest(
        claim.get("source_graph_revision_digest"), f"{field}.source_graph_revision_digest"
    )
    require_digest(claim.get("source_claim_state_digest"), f"{field}.source_claim_state_digest")
    validate_text_list(claim.get("limitations"), f"{field}.limitations", maximum_items=16)
    validate_text_list(
        claim.get("evidence_references"), f"{field}.evidence_references", maximum_items=16
    )
    status = claim.get("publication_status")
    state = claim.get("claim_state")
    level = claim.get("evidence_level")
    if status not in PUBLICATION_STATUSES:
        raise PublicationError(f"{field}.publication_status: invalid")
    if state not in CLAIM_STATES:
        raise PublicationError(f"{field}.claim_state: invalid")
    if level not in EVIDENCE_LEVELS:
        raise PublicationError(f"{field}.evidence_level: invalid")
    if state == "verified_factual" and level == "none":
        raise PublicationError(f"{field}: verified factual state requires evidence")
    if status == "published" and state in UNSAFE_STATES:
        raise PublicationError(f"{field}: unsafe claim state cannot be published as current")
    if claim.get("owner_approved") is not True:
        raise PublicationError(f"{field}.owner_approved: must be true")
    if claim.get("causal_conclusion") != "not_inferred":
        raise PublicationError(f"{field}.causal_conclusion: causation is forbidden")
    if claim.get("public_data_class") != "non_identifying_aggregate_or_documentary":
        raise PublicationError(f"{field}.public_data_class: private evidence is forbidden")
    if claim.get("locale") != "en-GB":
        raise PublicationError(f"{field}.locale: only reviewed en-GB is supported")
    reviewed = parse_time(claim.get("reviewed_at"), f"{field}.reviewed_at")
    expires = parse_time(claim.get("expires_at"), f"{field}.expires_at")
    if reviewed > at or reviewed >= expires:
        raise PublicationError(f"{field}: review time is invalid")
    if expires <= at:
        raise PublicationError(f"{field}: approval is stale or expired")
    source = claim.get("source_state")
    if not isinstance(source, dict):
        raise PublicationError(f"{field}.source_state: expected object")
    require_keys(source, SOURCE_STATE_KEYS, f"{field}.source_state")
    if any(not isinstance(source.get(key), bool) for key in SOURCE_STATE_KEYS):
        raise PublicationError(f"{field}.source_state: every value must be boolean")
    required_flag = {
        "missing": "missing_evidence",
        "withdrawn": "withdrawn_evidence",
        "conflicting": "contradictory_evidence",
    }.get(status)
    if required_flag is not None and source.get(required_flag) is not True:
        raise PublicationError(f"{field}: {status} status conflicts with source state")
    if status == "published" and any(source.values()):
        raise PublicationError(f"{field}: current publication cannot hide adverse source state")
    corrections = claim.get("corrections")
    if not isinstance(corrections, list) or len(corrections) > 16:
        raise PublicationError(f"{field}.corrections: expected up to 16 entries")
    correction_times: list[datetime] = []
    for index, correction in enumerate(corrections):
        correction_field = f"{field}.corrections[{index}]"
        if not isinstance(correction, dict):
            raise PublicationError(f"{correction_field}: expected object")
        require_keys(correction, CORRECTION_KEYS, correction_field)
        correction_times.append(
            parse_time(correction.get("corrected_at"), f"{correction_field}.corrected_at")
        )
        require_string(correction.get("summary"), f"{correction_field}.summary", maximum=500)
        require_digest(correction.get("supersedes_digest"), f"{correction_field}.supersedes_digest")
    if correction_times != sorted(correction_times) or any(
        value > reviewed for value in correction_times
    ):
        raise PublicationError(f"{field}.corrections: must be ordered and reviewed")
    if status == "corrected" and not corrections:
        raise PublicationError(f"{field}: corrected publication requires correction history")
    programme_url = claim.get("related_programme_url")
    if programme_url is not None and (
        not isinstance(programme_url, str) or not PROGRAMME_URL.fullmatch(programme_url)
    ):
        raise PublicationError(f"{field}.related_programme_url: invalid")
    serialized = json.dumps(claim, ensure_ascii=False)
    if PRIVATE_VALUE.search(serialized):
        raise PublicationError(f"{field}: private locator or subject reference is forbidden")
    if not claim_id:
        raise PublicationError(f"{field}.claim_id: invalid")


def validate_inputs(publication: dict[str, Any], at: datetime) -> EvidenceInputs:
    """Validate a disabled or exact approved public evidence projection."""

    require_keys(publication, TOP_KEYS, "publication")
    if publication.get("schema_id") != SCHEMA_ID:
        raise PublicationError("publication.schema_id: unsupported schema")
    parse_time(publication.get("generated_at"), "publication.generated_at")
    claims = publication.get("claims")
    if not isinstance(claims, list) or len(claims) > 256:
        raise PublicationError("publication.claims: expected up to 256 entries")
    state = publication.get("publication_state")
    if state == "disabled":
        if publication.get("projection_sha256") is not None or claims:
            raise PublicationError("disabled publication must have null digest and zero claims")
        return EvidenceInputs(publication, at)
    if state != "approved":
        raise PublicationError("publication.publication_state: expected disabled or approved")
    if not claims:
        raise PublicationError("approved publication requires at least one claim")
    declared = require_digest(publication.get("projection_sha256"), "publication.projection_sha256")
    if projection_digest(publication) != declared:
        raise PublicationError("publication projection digest does not match canonical content")
    identifiers: list[str] = []
    slugs: set[str] = set()
    for index, claim in enumerate(claims):
        field = f"publication.claims[{index}]"
        if not isinstance(claim, dict):
            raise PublicationError(f"{field}: expected object")
        validate_claim(claim, field, at)
        claim_id = str(claim["claim_id"])
        slug = str(claim["slug"])
        if claim_id in identifiers or slug in slugs:
            raise PublicationError(f"{field}: duplicate claim ID or slug")
        identifiers.append(claim_id)
        slugs.add(slug)
    if identifiers != sorted(identifiers):
        raise PublicationError("publication.claims: claim IDs must be ascending")
    return EvidenceInputs(publication, at)


def page_head(title: str, description: str, canonical: str, depth: int) -> str:
    """Render shared strict metadata and local assets."""

    prefix = "../" * depth
    return f"""<!DOCTYPE html>
{MARKER}
<html lang="en-GB" class="no-js">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="color-scheme" content="dark light">
  <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'self'; form-action 'self'; upgrade-insecure-requests">
  <script src="{prefix}js/boot.js"></script>
  <title>{escape(title)}</title>
  <meta name="description" content="{escape(description, quote=True)}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{escape(title, quote=True)}">
  <meta property="og:description" content="{escape(description, quote=True)}">
  <meta property="og:url" content="{escape(canonical, quote=True)}">
  <meta property="og:image" content="https://fluctara.com/assets/screenshot.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="Fluctara app-first session surface with a cyan sinusoidal signal">
  <meta property="og:locale" content="en_GB">
  <meta property="og:site_name" content="Fluctara">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{escape(title, quote=True)}">
  <meta name="twitter:description" content="{escape(description, quote=True)}">
  <meta name="twitter:image" content="https://fluctara.com/assets/screenshot.png">
  <meta name="twitter:image:alt" content="Fluctara app-first session surface with a cyan sinusoidal signal">
  <link rel="canonical" href="{escape(canonical, quote=True)}">
  <link rel="alternate" hreflang="en-GB" href="{escape(canonical, quote=True)}">
  <link rel="alternate" hreflang="x-default" href="{escape(canonical, quote=True)}">
  <link rel="icon" href="{prefix}assets/favicon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="{prefix}css/main.css">
  <script src="{prefix}js/main.js" defer></script>
{render_block(canonical, title, description, home=False)}
</head>"""


def navigation(current: str = "evidence") -> str:
    """Render shared public trust navigation with one current route."""

    evidence_current = ' aria-current="page"' if current == "evidence" else ""
    reliability_current = ' aria-current="page"' if current == "reliability" else ""
    return f"""<body>
<a href="#main-content" class="skip-link">Skip to content</a>
<nav class="nav nav-scrolled" aria-label="Main navigation">
  <div class="container">
    <a href="/" class="nav-brand" aria-label="Fluctara home">Fluctara</a>
    <ul class="nav-links" id="primary-navigation">
      <li><a href="/programmes/">Programmes</a></li>
      <li><a href="/collections/">Collections</a></li>
      <li><a href="/#how-it-works">How it works</a></li>
      <li><a href="/evidence/"{evidence_current}>Evidence</a></li>
      <li><a href="/reliability/"{reliability_current}>Reliability</a></li>
      <li><a href="/#research-and-experimental">Research</a></li>
      <li><a href="/#safety">Safety</a></li>
      <li><a href="/#support">Support</a></li>
      <li><a href="https://app.fluctara.com/session" class="nav-app-link" data-conversion="open-app">Open App</a></li>
      <li><button class="theme-toggle" type="button" aria-label="Switch to light theme" title="Switch colour theme"><span class="icon-sun" aria-hidden="true">&#9728;</span><span class="icon-moon" aria-hidden="true">&#9790;</span></button></li>
    </ul>
    <button class="hamburger" type="button" aria-label="Open navigation" aria-expanded="false" aria-controls="primary-navigation"><span></span><span></span><span></span></button>
  </div>
</nav>"""


def footer(depth: int) -> str:
    """Render shared public footer."""

    prefix = "../" * depth
    return f"""</main>
<footer id="support" class="footer">
  <div class="container">
    <div class="footer-grid footer-grid-expanded">
      <div><h2 class="footer-brand">Fluctara</h2><p>Research-led audio software with explicit evidence, safety, and experimental boundaries.</p></div>
      <div><h3>Explore</h3><a href="/programmes/">Programmes</a><a href="/collections/">Collections</a><a href="https://app.fluctara.com/session">Open App</a></div>
      <div><h3>Trust</h3><a href="/evidence/">Evidence</a><a href="/reliability/">Reliability</a><a href="/#research-and-experimental">Research</a><a href="/#safety">Safety</a></div>
      <div><h3>Help and legal</h3><a href="mailto:protoscience@anulum.li">Contact support</a><a href="{prefix}accessibility.html">Accessibility</a><a href="{prefix}privacy-policy.html">Privacy Policy</a><a href="{prefix}terms.html">Terms of Service</a></div>
    </div>
    <div class="footer-bottom"><span>Fluctara &middot; Anulum Institute &middot; 2026</span><span>English source &middot; German publication pending reviewed translation</span></div>
  </div>
</footer>
</body>
</html>
"""


def publication_label(status: str) -> str:
    """Render an explicit publication-state label."""

    labels = {
        "published": ("status-implemented", "Current reviewed record"),
        "missing": ("status-unavailable", "Evidence missing"),
        "withdrawn": ("status-boundary", "Evidence withdrawn"),
        "corrected": ("status-qualified", "Corrected record"),
        "conflicting": ("status-boundary", "Conflicting evidence"),
    }
    css_class, label = labels[status]
    return f'<span class="status-pill {css_class}">{label}</span>'


def claim_label(state: str) -> str:
    """Render one controlled Evidence Lens claim state."""

    labels = {
        "verified_factual": ("status-implemented", "Verified factual"),
        "implemented_only": ("status-implemented", "Implemented only"),
        "qualified_limited": ("status-qualified", "Qualified — limited"),
        "hypothesis_nonclinical": ("status-research", "Non-clinical hypothesis"),
        "cultural_nonclinical": ("status-experimental", "Cultural — non-clinical"),
        "stale": ("status-unavailable", "Stale"),
        "unsupported": ("status-unavailable", "Unsupported"),
        "mixed_net_impression": ("status-boundary", "Mixed net impression"),
        "prohibited": ("status-boundary", "Prohibited claim"),
    }
    css_class, label = labels[state]
    return f'<span class="status-pill {css_class}">{label}</span>'


def filter_group(claim: dict[str, Any]) -> str:
    """Map one record to a stable accessible filter group."""

    status = str(claim["publication_status"])
    state = str(claim["claim_state"])
    if status in {"missing", "withdrawn", "conflicting"}:
        return "unavailable"
    if status == "corrected" or state in UNSAFE_STATES:
        return "correction"
    return {
        "verified_factual": "factual",
        "implemented_only": "implemented",
        "qualified_limited": "qualified",
        "hypothesis_nonclinical": "research",
        "cultural_nonclinical": "research",
    }[state]


def breadcrumb(items: list[tuple[str, str | None]]) -> str:
    """Render BreadcrumbList microdata from label and optional URL pairs."""

    values: list[str] = []
    for index, (label, url) in enumerate(items, start=1):
        name = f'<span itemprop="name">{escape(label)}</span>'
        content = f'<a itemprop="item" href="{escape(url, quote=True)}">{name}</a>' if url else name
        values.append(
            '<li itemprop="itemListElement" itemscope itemtype="https://schema.org/ListItem">'
            f'{content}<meta itemprop="position" content="{index}"></li>'
        )
    return (
        '<nav class="breadcrumbs" aria-label="Breadcrumb"><ol itemscope '
        'itemtype="https://schema.org/BreadcrumbList">' + "".join(values) + "</ol></nav>"
    )


def lens_guide() -> str:
    """Render the fixed comprehension framework used by every Evidence page."""

    return """<section class="container evidence-guide" aria-labelledby="read-lens-title">
  <div><p class="section-label">How to read the lens</p><h2 id="read-lens-title">A record answers a bounded question</h2><p>Claim state and evidence level are separate. Software can exist without evidence of a human outcome, and a study can exist without proving this exact product or setup.</p></div>
  <ol>
    <li><strong>State</strong><span>What kind of statement is this?</span></li>
    <li><strong>Setup</strong><span>Where and for whom was it examined?</span></li>
    <li><strong>Result</strong><span>What was observed or implemented?</span></li>
    <li><strong>Limits</strong><span>What remains uncertain, missing, or corrected?</span></li>
  </ol>
</section>"""


def render_index(inputs: EvidenceInputs) -> str:
    """Render the public Evidence Lens index and progressive filters."""

    claims = inputs.publication["claims"]
    cards: list[str] = []
    groups: set[str] = set()
    for claim in claims:
        group = filter_group(claim)
        groups.add(group)
        cards.append(
            f"""<article class="evidence-card" data-evidence-card data-evidence-group="{group}">
  <div class="evidence-card-labels">{publication_label(claim["publication_status"])}{claim_label(claim["claim_state"])}</div>
  <h2><a href="/evidence/{escape(claim["slug"], quote=True)}/">{escape(claim["title"])}</a></h2>
  <p>{escape(claim["summary"])}</p>
  <dl><div><dt>Evidence level</dt><dd>{escape(claim["evidence_level"].replace("_", " "))}</dd></div><div><dt>Review expires</dt><dd>{escape(claim["expires_at"])}</dd></div></dl>
  <a class="text-link" href="/evidence/{escape(claim["slug"], quote=True)}/">Inspect exact evidence record <span aria-hidden="true">&rarr;</span></a>
</article>"""
        )
    if cards:
        labels = {
            "factual": "Factual",
            "implemented": "Implemented",
            "qualified": "Qualified",
            "research": "Research",
            "correction": "Corrections",
            "unavailable": "Missing or conflicting",
        }
        buttons = [
            '<button type="button" class="evidence-filter active" data-evidence-filter="all" aria-pressed="true">All</button>'
        ]
        buttons.extend(
            f'<button type="button" class="evidence-filter" data-evidence-filter="{group}" aria-pressed="false">{labels[group]}</button>'
            for group in labels
            if group in groups
        )
        explorer = f"""<section class="container evidence-explorer" aria-labelledby="public-records-title">
  <div class="evidence-explorer-heading"><div><p class="section-label">Reviewed records</p><h2 id="public-records-title">Public claim and evidence records</h2></div><p id="evidence-filter-status" class="evidence-filter-status" aria-live="polite">Showing all {len(cards)} records</p></div>
  <div class="evidence-filters" role="group" aria-label="Filter evidence records">{"".join(buttons)}</div>
  <noscript><p class="noscript-note">JavaScript is off. All approved records remain visible in source order.</p></noscript>
  <div class="evidence-grid" id="evidence-records">{"".join(cards)}</div>
</section>"""
    else:
        explorer = """<section class="container evidence-explorer" aria-labelledby="public-records-title">
  <div class="catalogue-empty evidence-empty">
    <span class="status-pill status-unavailable">Publication disabled</span>
    <h2 id="public-records-title">No public evidence records are currently approved</h2>
    <p>This empty state is intentional. Private inventories, internal graphs, draft reviews, and backend fixtures are not public evidence. Absence of a public record is not evidence for or against an outcome.</p>
    <a class="text-link" href="mailto:protoscience@anulum.li?subject=Fluctara%20evidence%20question">Ask about evidence status <span aria-hidden="true">&rarr;</span></a>
  </div>
</section>"""
    title = "Evidence Lens — Fluctara"
    description = "Inspect reviewed Fluctara claim states, evidence levels, setups, results, uncertainty, limitations, expiry, and corrections."
    canonical = "https://fluctara.com/evidence/"
    return (
        page_head(title, description, canonical, 1)
        + navigation()
        + '<main id="main-content" class="route-main evidence-main">'
        + breadcrumb([("Home", "/"), ("Evidence", None)])
        + f"""<section class="route-hero evidence-hero"><div class="container"><span class="status-pill status-research">Evidence Lens</span><p class="section-label">Public trust surface</p><h1>Inspect the evidence, including its limits</h1><p>{escape(description)}</p></div></section>"""
        + lens_guide()
        + explorer
        + """<aside class="container catalogue-boundary evidence-boundary"><h2>No causal inference</h2><p><strong>Not inferred.</strong> These records preserve provenance, missing evidence, withdrawals, contradictions, and corrections. They do not convert association, implementation, measurement, or study context into proof that Fluctara caused a personal outcome.</p></aside>"""
        + footer(1)
    )


def render_claim(claim: dict[str, Any]) -> str:
    """Render one exact reviewed evidence record."""

    canonical = f"https://fluctara.com/evidence/{claim['slug']}/"
    limitations = "".join(f"<li>{escape(value)}</li>" for value in claim["limitations"])
    references = "".join(f"<li>{escape(value)}</li>" for value in claim["evidence_references"])
    corrections = (
        "".join(
            f'<li><time datetime="{escape(item["corrected_at"], quote=True)}">{escape(item["corrected_at"])}</time><p>{escape(item["summary"])}</p><code>{escape(item["supersedes_digest"])}</code></li>'
            for item in claim["corrections"]
        )
        or "<li>No correction is published for this revision.</li>"
    )
    source = claim["source_state"]
    source_items = "".join(
        f"<li><span>{escape(label)}</span><strong>{'Yes' if source[key] else 'No'}</strong></li>"
        for key, label in (
            ("missing_evidence", "Missing evidence"),
            ("withdrawn_evidence", "Withdrawn evidence"),
            ("contradictory_evidence", "Contradictory evidence"),
        )
    )
    programme = (
        f'<p><a class="text-link" href="{escape(claim["related_programme_url"], quote=True)}">Review related programme <span aria-hidden="true">&rarr;</span></a></p>'
        if claim["related_programme_url"]
        else "<p>No public programme relationship is approved for this record.</p>"
    )
    return (
        page_head(f"{claim['title']} — Evidence — Fluctara", claim["summary"], canonical, 2)
        + navigation()
        + '<main id="main-content" class="route-main evidence-main">'
        + breadcrumb([("Home", "/"), ("Evidence", "/evidence/"), (claim["title"], None)])
        + f"""<article class="evidence-record">
  <section class="route-hero evidence-hero"><div class="container"><div class="evidence-card-labels">{publication_label(claim["publication_status"])}{claim_label(claim["claim_state"])}</div><p class="section-label">Evidence record &middot; {escape(claim["claim_id"])}</p><h1>{escape(claim["title"])}</h1><p>{escape(claim["summary"])}</p></div></section>
  <div class="container evidence-record-layout">
    <div class="evidence-record-content">
      <section><h2>Evidence context</h2><dl class="evidence-facts"><div><dt>Evidence type</dt><dd>{escape(claim["evidence_type"])}</dd></div><div><dt>Evidence level</dt><dd>{escape(claim["evidence_level"].replace("_", " "))}</dd></div><div><dt>Population or setup</dt><dd>{escape(claim["population_or_setup"])}</dd></div><div><dt>Result</dt><dd>{escape(claim["result"])}</dd></div><div><dt>Uncertainty</dt><dd>{escape(claim["uncertainty"])}</dd></div></dl></section>
      <section><h2>Limitations</h2><ul class="evidence-list">{limitations}</ul></section>
      <section><h2>Evidence references</h2><ul class="evidence-list">{references}</ul></section>
      <section><h2>Correction history</h2><ol class="correction-list">{corrections}</ol></section>
      <section><h2>Related programme</h2>{programme}</section>
    </div>
    <aside class="evidence-record-aside">
      <div class="source-state-panel"><h2>Source state</h2><ul>{source_items}</ul></div>
      <div class="review-panel"><h2>Publication custody</h2><p>Claim owner: {escape(claim["claim_owner"])}</p><p>Reviewed: {escape(claim["reviewed_at"])}</p><p>Expires: {escape(claim["expires_at"])}</p><p>Graph revision: {escape(claim["source_graph_revision_digest"])}</p><p>Claim state: {escape(claim["source_claim_state_digest"])}</p></div>
      <div class="catalogue-boundary evidence-causal-panel"><h2>Causal conclusion</h2><p><strong>Not inferred.</strong> This record does not prove that Fluctara caused an outcome.</p></div>
    </aside>
  </div>
</article>"""
        + footer(2)
    )


def expected_pages(inputs: EvidenceInputs) -> dict[Path, str]:
    """Return every exact generated output path and byte string."""

    pages = {Path("evidence/index.html"): render_index(inputs)}
    for claim in inputs.publication["claims"]:
        pages[Path("evidence") / claim["slug"] / "index.html"] = render_claim(claim)
    return pages


def generated_files(site: Path) -> set[Path]:
    """Find generated Evidence Lens pages below one site root."""

    root = site / "evidence"
    if not root.exists():
        return set()
    return {
        path.relative_to(site)
        for path in root.rglob("index.html")
        if MARKER in path.read_text(encoding="utf-8")
    }


def build(inputs: EvidenceInputs, site: Path) -> None:
    """Write exact pages and remove stale generated claim routes."""

    pages = expected_pages(inputs)
    stale = generated_files(site) - set(pages)
    for relative in sorted(stale, reverse=True):
        path = site / relative
        path.unlink()
        if path.parent != site:
            with contextlib.suppress(OSError):
                path.parent.rmdir()
    for relative, content in pages.items():
        path = site / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def validate_output(inputs: EvidenceInputs, site: Path) -> None:
    """Fail unless generated output exactly equals reviewed projection output."""

    expected = expected_pages(inputs)
    found = generated_files(site)
    if found != set(expected):
        raise PublicationError(
            f"generated page set mismatch: missing={sorted(set(expected) - found)}, "
            f"stale={sorted(found - set(expected))}"
        )
    for relative, content in expected.items():
        if (site / relative).read_text(encoding="utf-8") != content:
            raise PublicationError(f"generated page differs from projection: {relative}")


def load_inputs(args: argparse.Namespace) -> EvidenceInputs:
    """Load CLI inputs at the requested evaluation time."""

    publication = load_json(args.publication)
    at = parse_time(args.at, "--at") if args.at else datetime.now(UTC)
    return validate_inputs(publication, at)


def main() -> int:
    """Run the public evidence build, validation, or isolated self-test command."""

    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "validate"):
        sub = subparsers.add_parser(command)
        sub.add_argument("--publication", type=Path, required=True)
        sub.add_argument("--site", type=Path, required=True)
        sub.add_argument("--at")
    self_test = subparsers.add_parser("self-test")
    self_test.add_argument("--publication", type=Path, required=True)
    self_test.add_argument("--at", required=True)
    args = parser.parse_args()
    try:
        inputs = load_inputs(args)
        if args.command == "self-test":
            with tempfile.TemporaryDirectory(prefix="fluctara-public-evidence-") as temporary:
                site = Path(temporary)
                build(inputs, site)
                validate_output(inputs, site)
                print(f"public-evidence-self-test: PASS ({len(expected_pages(inputs))} pages)")
            return 0
        if args.command == "build":
            build(inputs, args.site)
        else:
            validate_output(inputs, args.site)
        print(f"public-evidence-{args.command}: PASS ({len(inputs.publication['claims'])} claims)")
        return 0
    except (OSError, json.JSONDecodeError, PublicationError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
