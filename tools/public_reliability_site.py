# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — governed public reliability and correction ledger
"""Build a public reliability ledger from an exact, reviewed projection."""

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
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any

from tools.public_site_shell import breadcrumb, footer, navigation, page_head

MARKER = "<!-- generated-by: fluctara-public-reliability-v1 -->"
SCHEMA_ID = "fluctara.public-reliability-publication.v1"
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
EVIDENCE_URL = re.compile(r"^/evidence(?:/[a-z0-9]+(?:-[a-z0-9]+)*)?/$")
PRIVATE = re.compile(
    r"subject:[0-9a-f]{16,}|(?:^|[\s'\"])(?:/home/|/media/|docs/internal/|src/|tests/)",
    re.IGNORECASE,
)
TOP_KEYS = {
    "schema_id",
    "publication_state",
    "generated_at",
    "projection_sha256",
    "review_policy",
    "records",
}
POLICY_KEYS = {
    "public_delay_hours",
    "status_max_age_hours",
    "incident_detail_policy",
    "approved_by",
    "reviewed_at",
    "expires_at",
    "source_policy_digest",
}
RECORD_KEYS = {
    "record_id",
    "slug",
    "title",
    "summary",
    "record_type",
    "status",
    "severity",
    "scope",
    "compatibility",
    "public_impact",
    "current_guidance",
    "reviewed_sources",
    "source_digest",
    "previous_revision_digest",
    "revision",
    "recorded_at",
    "public_after",
    "reviewed_at",
    "status_checked_at",
    "expires_at",
    "owner_approved",
    "security_approved",
    "public_data_class",
    "incident_detail_policy",
    "correction_history",
    "related_evidence_url",
}
CORRECTION_KEYS = {"revision", "corrected_at", "summary", "supersedes_digest"}
RECORD_TYPES = {
    "release_quality",
    "known_issue",
    "correction",
    "withdrawal",
    "compatibility",
    "incident_recovery",
    "evidence_change",
}
STATUSES = {"current", "degraded", "corrected", "withdrawn", "resolved", "monitoring"}
SEVERITIES = {"information", "low", "moderate", "high"}


class ReliabilityError(ValueError):
    """Raised when a public reliability projection or output is invalid."""


@dataclass(frozen=True)
class ReliabilityInputs:
    """Validated publication and its evaluation time."""

    publication: dict[str, Any]
    at: datetime


def load_json(path: Path) -> dict[str, Any]:
    """Load one JSON object."""

    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ReliabilityError(f"{path}: root must be an object")
    return value


def parse_time(value: Any, field: str) -> datetime:
    """Parse one timezone-aware ISO date-time."""

    if not isinstance(value, str):
        raise ReliabilityError(f"{field}: expected ISO date-time string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ReliabilityError(f"{field}: invalid ISO date-time") from error
    if parsed.tzinfo is None:
        raise ReliabilityError(f"{field}: timezone is required")
    return parsed.astimezone(UTC)


def exact_keys(value: dict[str, Any], expected: set[str], field: str) -> None:
    """Require a closed object shape."""

    missing = sorted(expected - set(value))
    extra = sorted(set(value) - expected)
    if missing or extra:
        raise ReliabilityError(f"{field}: missing={missing}, extra={extra}")


def text(value: Any, field: str, maximum: int = 1000) -> str:
    """Validate one bounded public text value."""

    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ReliabilityError(f"{field}: expected non-empty text up to {maximum} chars")
    normalized = value.strip()
    if PRIVATE.search(normalized):
        raise ReliabilityError(f"{field}: private or exploit-oriented locator is forbidden")
    return normalized


def digest(value: Any, field: str) -> str:
    """Validate one lowercase prefixed SHA-256 digest."""

    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise ReliabilityError(f"{field}: expected sha256:<lowercase digest>")
    return value


def projection_digest(publication: dict[str, Any]) -> str:
    """Hash the canonical projection without its self-referential digest."""

    payload = copy.deepcopy(publication)
    payload.pop("projection_sha256", None)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode()).hexdigest()}"


def validate_policy(value: Any, at: datetime) -> dict[str, Any]:
    """Validate the owner/security disclosure policy."""

    if not isinstance(value, dict):
        raise ReliabilityError("publication.review_policy: expected object")
    exact_keys(value, POLICY_KEYS, "publication.review_policy")
    delay = value.get("public_delay_hours")
    maximum_age = value.get("status_max_age_hours")
    if not isinstance(delay, int) or isinstance(delay, bool) or not 24 <= delay <= 720:
        raise ReliabilityError("publication.review_policy.public_delay_hours: expected 24..720")
    if (
        not isinstance(maximum_age, int)
        or isinstance(maximum_age, bool)
        or not 1 <= maximum_age <= 168
    ):
        raise ReliabilityError("publication.review_policy.status_max_age_hours: expected 1..168")
    if value.get("incident_detail_policy") != "aggregate_redacted_only":
        raise ReliabilityError("publication.review_policy.incident_detail_policy: invalid")
    if value.get("approved_by") != ["owner", "security"]:
        raise ReliabilityError("publication.review_policy.approved_by: owner and security required")
    reviewed = parse_time(value.get("reviewed_at"), "publication.review_policy.reviewed_at")
    expires = parse_time(value.get("expires_at"), "publication.review_policy.expires_at")
    if reviewed > at or reviewed >= expires or expires <= at:
        raise ReliabilityError("publication.review_policy: review is future, expired, or unordered")
    digest(value.get("source_policy_digest"), "publication.review_policy.source_policy_digest")
    return value


def validate_record(
    record: dict[str, Any], index: int, policy: dict[str, Any], at: datetime
) -> None:
    """Validate one public, redacted reliability revision."""

    field = f"publication.records[{index}]"
    exact_keys(record, RECORD_KEYS, field)
    text(record.get("record_id"), f"{field}.record_id", 128)
    slug = text(record.get("slug"), f"{field}.slug", 96)
    if not SLUG.fullmatch(slug):
        raise ReliabilityError(f"{field}.slug: invalid")
    for name, maximum in (
        ("title", 160),
        ("summary", 500),
        ("scope", 1000),
        ("compatibility", 1000),
        ("public_impact", 1000),
        ("current_guidance", 1000),
    ):
        text(record.get(name), f"{field}.{name}", maximum)
    if record.get("record_type") not in RECORD_TYPES:
        raise ReliabilityError(f"{field}.record_type: invalid")
    if record.get("status") not in STATUSES:
        raise ReliabilityError(f"{field}.status: invalid")
    if record.get("severity") not in SEVERITIES:
        raise ReliabilityError(f"{field}.severity: invalid")
    sources = record.get("reviewed_sources")
    if not isinstance(sources, list) or not 1 <= len(sources) <= 16:
        raise ReliabilityError(f"{field}.reviewed_sources: expected 1..16 entries")
    normalized_sources = [text(item, f"{field}.reviewed_sources", 500) for item in sources]
    if len(set(normalized_sources)) != len(normalized_sources):
        raise ReliabilityError(f"{field}.reviewed_sources: duplicates are forbidden")
    digest(record.get("source_digest"), f"{field}.source_digest")
    previous = record.get("previous_revision_digest")
    revision = record.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise ReliabilityError(f"{field}.revision: expected positive integer")
    if (revision == 1 and previous is not None) or (revision > 1 and previous is None):
        raise ReliabilityError(f"{field}.previous_revision_digest: inconsistent with revision")
    if previous is not None:
        digest(previous, f"{field}.previous_revision_digest")
    recorded = parse_time(record.get("recorded_at"), f"{field}.recorded_at")
    public_after = parse_time(record.get("public_after"), f"{field}.public_after")
    reviewed = parse_time(record.get("reviewed_at"), f"{field}.reviewed_at")
    checked = parse_time(record.get("status_checked_at"), f"{field}.status_checked_at")
    expires = parse_time(record.get("expires_at"), f"{field}.expires_at")
    required_delay = timedelta(hours=policy["public_delay_hours"])
    if public_after < recorded + required_delay or public_after > at:
        raise ReliabilityError(f"{field}.public_after: disclosure delay has not elapsed")
    if not recorded <= checked <= reviewed <= at or reviewed >= expires or expires <= at:
        raise ReliabilityError(f"{field}: record times are future, expired, or unordered")
    if record.get("owner_approved") is not True or record.get("security_approved") is not True:
        raise ReliabilityError(f"{field}: owner and security approvals are required")
    if record.get("public_data_class") != "aggregate_redacted_non_exploit":
        raise ReliabilityError(f"{field}.public_data_class: invalid")
    if record.get("incident_detail_policy") != policy["incident_detail_policy"]:
        raise ReliabilityError(f"{field}.incident_detail_policy: policy mismatch")
    corrections = record.get("correction_history")
    if not isinstance(corrections, list) or len(corrections) != revision - 1:
        raise ReliabilityError(f"{field}.correction_history: must contain every prior revision")
    for correction_index, correction in enumerate(corrections, start=1):
        correction_field = f"{field}.correction_history[{correction_index - 1}]"
        if not isinstance(correction, dict):
            raise ReliabilityError(f"{correction_field}: expected object")
        exact_keys(correction, CORRECTION_KEYS, correction_field)
        if correction.get("revision") != correction_index:
            raise ReliabilityError(f"{correction_field}.revision: immutable sequence required")
        if (
            parse_time(correction.get("corrected_at"), f"{correction_field}.corrected_at")
            > reviewed
        ):
            raise ReliabilityError(f"{correction_field}.corrected_at: later than review")
        text(correction.get("summary"), f"{correction_field}.summary", 500)
        digest(correction.get("supersedes_digest"), f"{correction_field}.supersedes_digest")
    if revision > 1 and corrections[-1]["supersedes_digest"] != previous:
        raise ReliabilityError(f"{field}: previous revision digest must match latest correction")
    related = record.get("related_evidence_url")
    if related is not None and (
        not isinstance(related, str) or not EVIDENCE_URL.fullmatch(related)
    ):
        raise ReliabilityError(f"{field}.related_evidence_url: invalid")


def validate_inputs(publication: dict[str, Any], at: datetime) -> ReliabilityInputs:
    """Validate a disabled or exact approved public reliability projection."""

    exact_keys(publication, TOP_KEYS, "publication")
    if publication.get("schema_id") != SCHEMA_ID:
        raise ReliabilityError("publication.schema_id: unsupported schema")
    parse_time(publication.get("generated_at"), "publication.generated_at")
    records = publication.get("records")
    if not isinstance(records, list) or len(records) > 256:
        raise ReliabilityError("publication.records: expected up to 256 entries")
    state = publication.get("publication_state")
    if state == "disabled":
        if (
            publication.get("projection_sha256") is not None
            or publication.get("review_policy") is not None
            or records
        ):
            raise ReliabilityError(
                "disabled publication must contain no approved policy or records"
            )
        return ReliabilityInputs(publication, at)
    if state != "approved" or not records:
        raise ReliabilityError("approved publication requires at least one record")
    policy = validate_policy(publication.get("review_policy"), at)
    declared = digest(publication.get("projection_sha256"), "publication.projection_sha256")
    if projection_digest(publication) != declared:
        raise ReliabilityError("publication projection digest does not match canonical content")
    identifiers: list[str] = []
    slugs: set[str] = set()
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ReliabilityError(f"publication.records[{index}]: expected object")
        validate_record(record, index, policy, at)
        record_id = str(record["record_id"])
        if record_id in identifiers or record["slug"] in slugs:
            raise ReliabilityError(f"publication.records[{index}]: duplicate ID or slug")
        identifiers.append(record_id)
        slugs.add(str(record["slug"]))
    if identifiers != sorted(identifiers):
        raise ReliabilityError("publication.records: record IDs must be ascending")
    return ReliabilityInputs(publication, at)


def status_label(status: str) -> str:
    """Render a controlled status badge."""

    css_class = {
        "current": "status-implemented",
        "resolved": "status-implemented",
        "corrected": "status-qualified",
        "monitoring": "status-qualified",
        "degraded": "status-boundary",
        "withdrawn": "status-unavailable",
    }[status]
    return (
        f'<span class="status-pill {css_class}">{escape(status.replace("_", " ").title())}</span>'
    )


def stale(record: dict[str, Any], policy: dict[str, Any], at: datetime) -> bool:
    """Return whether a displayed status exceeded its reviewed freshness window."""

    checked = parse_time(record["status_checked_at"], "record.status_checked_at")
    return checked + timedelta(hours=policy["status_max_age_hours"]) < at


def render_record(record: dict[str, Any], policy: dict[str, Any], at: datetime) -> str:
    """Render one public ledger record with its full correction history."""

    stale_warning = (
        '<p class="catalogue-notice" role="status"><strong>Status check overdue.</strong> '
        "Treat this record as stale until the next reviewed update.</p>"
        if stale(record, policy, at)
        else ""
    )
    history = (
        "".join(
            (
                f'''<li><strong>Revision {item["revision"]}</strong> · <time datetime="'''
                f"""{escape(item["corrected_at"], quote=True)}">{escape(item["corrected_at"])}"""
                f"</time><p>{escape(item['summary'])}</p><code>"
                f"{escape(item['supersedes_digest'])}</code></li>"
            )
            for item in record["correction_history"]
        )
        or "<li>No earlier revision exists.</li>"
    )
    evidence = (
        (
            f'''<a class="text-link" href="{escape(record["related_evidence_url"], quote=True)}'''
            '">Inspect related evidence <span aria-hidden="true">&rarr;</span></a>'
        )
        if record["related_evidence_url"]
        else "<p>No public evidence record is linked.</p>"
    )
    return (
        '<article class="evidence-card reliability-card">\n'
        f"""  <div class="evidence-card-labels">{status_label(record["status"])}<span """
        'class="status-pill status-research">'
        f"{escape(record['record_type'].replace('_', ' ').title())}</span></div>\n"
        f"""  <p class="section-label">{escape(record["record_id"])} · revision """
        f"{record['revision']}</p>\n"
        f"  <h2>{escape(record['title'])}</h2><p>{escape(record['summary'])}</p>"
        f"{stale_warning}\n"
        '  <dl class="evidence-facts"><div><dt>Severity</dt><dd>'
        f"{escape(record['severity'].title())}</dd></div><div><dt>Scope</dt><dd>"
        f"{escape(record['scope'])}</dd></div><div><dt>Compatibility</dt><dd>"
        f"{escape(record['compatibility'])}</dd></div><div><dt>Public impact</dt><dd>"
        f"{escape(record['public_impact'])}</dd></div><div><dt>Current guidance</dt><dd>"
        f"{escape(record['current_guidance'])}</dd></div><div><dt>Status checked</dt><dd>"
        f"{escape(record['status_checked_at'])}</dd></div></dl>\n"
        "  <details><summary>Immutable correction history</summary><ol "
        f'class="correction-list">{history}</ol></details>\n'
        "  <details><summary>Publication custody</summary><p>Owner and security approved. "
        "Public detail class: aggregate, redacted, non-exploit.</p><p>Source digest: <code>"
        f"{escape(record['source_digest'])}</code></p><p>Review expires: "
        f"{escape(record['expires_at'])}</p></details>\n"
        f"  {evidence}\n"
        "</article>"
    )


def render_index(inputs: ReliabilityInputs) -> str:
    """Render the accessible, indexable reliability ledger."""

    records = inputs.publication["records"]
    if records:
        policy = inputs.publication["review_policy"]
        content = "".join(render_record(record, policy, inputs.at) for record in records)
        ledger = (
            f'<div class="evidence-grid" aria-label="Reviewed reliability records">{content}</div>'
        )
        policy_copy = (
            f"Public updates wait at least {policy['public_delay_hours']} hours after the "
            "source record. Status checks become visibly stale after "
            f"{policy['status_max_age_hours']} hours."
        )
    else:
        ledger = (
            '<div class="catalogue-empty evidence-empty"><span class="status-pill '
            'status-unavailable">Publication disabled</span><h2>No reliability records are '
            "currently approved for public display</h2><p>This route is ready, but private "
            "incidents, draft reviews, operational identifiers, exploit detail, and "
            "unreviewed claims are never used as public content.</p></div>"
        )
        policy_copy = (
            "Publication remains disabled until both owner and security approve the exact "
            "redacted projection."
        )
    title = "Reliability and corrections — Fluctara"
    description = (
        "Review Fluctara release quality, known issues, corrections, withdrawals, "
        "compatibility, recovery status, and evidence changes."
    )
    return (
        page_head(title, description, "https://fluctara.com/reliability/", 1, marker=MARKER)
        + navigation("/reliability/")
        + '<main id="main-content" class="route-main evidence-main">'
        + breadcrumb([("Home", "/"), ("Reliability and corrections", None)])
        + (
            '<section class="route-hero evidence-hero"><div class="container"><span '
            'class="status-pill status-research">Reliability ledger</span><p '
            'class="section-label">Public trust surface</p><h1>Reliability includes what '
            f"changed</h1><p>{escape(description)}</p></div></section>\n"
            '<section class="container evidence-guide" '
            'aria-labelledby="ledger-policy"><div><p class="section-label">Disclosure '
            'policy</p><h2 id="ledger-policy">Reviewed, delayed, and redacted</h2><p>'
            f"{escape(policy_copy)}</p></div><ol><li><strong>Quality</strong><span>Aggregate "
            "release status and "
            "compatibility.</span></li><li><strong>Issues</strong><span>Known public impact "
            "without exploit detail.</span></li><li><strong>Corrections</strong><span>Every "
            "prior public revision remains "
            "visible.</span></li><li><strong>Freshness</strong><span>Overdue status checks "
            "display an explicit warning.</span></li></ol></section>\n"
            '<section class="container evidence-explorer" '
            'aria-labelledby="ledger-records"><div class="evidence-explorer-heading"><div><p '
            'class="section-label">Reviewed records</p><h2 id="ledger-records">Release, '
            f"correction, and recovery history</h2></div></div>{ledger}</section>\n"
            '<aside class="container catalogue-boundary evidence-boundary"><h2>Disclosure '
            "boundary</h2><p>Public records contain aggregate, redacted, non-exploit "
            "information only. Silence or delay is not proof that no issue exists. "
            "Security-sensitive detail and private user data remain outside this "
            "projection.</p></aside>"
        )
        + footer(1, "https://fluctara.com/reliability/")
    )


def expected_pages(inputs: ReliabilityInputs) -> dict[Path, str]:
    """Return the exact generated output set."""

    return {Path("reliability/index.html"): render_index(inputs)}


def build(inputs: ReliabilityInputs, site: Path) -> None:
    """Write the exact generated ledger and remove obsolete generated detail routes."""

    expected = expected_pages(inputs)
    root = site / "reliability"
    if root.exists():
        for path in sorted(root.rglob("index.html"), reverse=True):
            relative = path.relative_to(site)
            if MARKER in path.read_text(encoding="utf-8") and relative not in expected:
                path.unlink()
                with contextlib.suppress(OSError):
                    path.parent.rmdir()
    for relative, content in expected.items():
        path = site / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def validate_output(inputs: ReliabilityInputs, site: Path) -> None:
    """Require the deployed ledger to equal the reviewed projection byte for byte."""

    expected = expected_pages(inputs)
    found = {
        path.relative_to(site)
        for path in (site / "reliability").rglob("index.html")
        if MARKER in path.read_text(encoding="utf-8")
    }
    if found != set(expected):
        raise ReliabilityError(
            f"generated route set differs: expected={sorted(expected)}, found={sorted(found)}"
        )
    for relative, content in expected.items():
        if (site / relative).read_text(encoding="utf-8") != content:
            raise ReliabilityError(f"generated page differs from projection: {relative}")


def load_inputs(args: argparse.Namespace) -> ReliabilityInputs:
    """Load CLI inputs at an explicit or current evaluation time."""

    at = parse_time(args.at, "--at") if args.at else datetime.now(UTC)
    return validate_inputs(load_json(args.publication), at)


def main() -> int:
    """Run build, validation, or isolated deterministic self-test."""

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
            with tempfile.TemporaryDirectory(prefix="fluctara-public-reliability-") as temporary:
                site = Path(temporary)
                build(inputs, site)
                validate_output(inputs, site)
            print("public-reliability-self-test: PASS")
            return 0
        if args.command == "build":
            build(inputs, args.site)
        else:
            validate_output(inputs, args.site)
        print(
            f"public-reliability-{args.command}: PASS ("
            f"{len(inputs.publication['records'])} records)"
        )
        return 0
    except (OSError, json.JSONDecodeError, ReliabilityError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
