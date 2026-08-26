# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public reliability ledger contract tests

from __future__ import annotations

import copy
import json
import runpy
import shutil
import sys
from argparse import Namespace
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import tools.public_reliability_site as reliability
from jsonschema import Draft202012Validator, FormatChecker  # type: ignore[import-untyped]
from tools.public_site_gate import validate as validate_public_site

ROOT = Path(__file__).parents[2]
SCHEMA = ROOT / "schemas/fluctara.public-reliability-publication.v1.schema.json"
DISABLED = ROOT / "docs/site/data/public_reliability.json"
AT = datetime(2026, 8, 26, 12, tzinfo=UTC)
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64
DIGEST_C = "sha256:" + "c" * 64


def record(
    record_id: str,
    slug: str,
    *,
    revision: int = 1,
    stale: bool = False,
    related: str | None = None,
) -> dict[str, Any]:
    history = []
    previous = None
    if revision == 2:
        previous = DIGEST_B
        history = [
            {
                "revision": 1,
                "corrected_at": "2026-08-25T09:00:00Z",
                "summary": "Corrected the earlier compatibility wording.",
                "supersedes_digest": DIGEST_B,
            }
        ]
    return {
        "record_id": record_id,
        "slug": slug,
        "title": f"Reliability record {record_id}",
        "summary": "A reviewed aggregate release statement.",
        "record_type": "correction" if revision > 1 else "release_quality",
        "status": "corrected" if revision > 1 else "current",
        "severity": "information",
        "scope": "Public static release artefacts.",
        "compatibility": "Current supported web clients.",
        "public_impact": "No user data or exploit detail is included.",
        "current_guidance": "Review the current release notes before use.",
        "reviewed_sources": ["Reviewed release receipt and aggregate test summary."],
        "source_digest": DIGEST_A,
        "previous_revision_digest": previous,
        "revision": revision,
        "recorded_at": "2026-08-24T08:00:00Z",
        "public_after": "2026-08-25T08:00:00Z",
        "reviewed_at": "2026-08-26T11:00:00Z",
        "status_checked_at": "2026-08-24T09:00:00Z" if stale else "2026-08-26T10:00:00Z",
        "expires_at": "2026-09-26T11:00:00Z",
        "owner_approved": True,
        "security_approved": True,
        "public_data_class": "aggregate_redacted_non_exploit",
        "incident_detail_policy": "aggregate_redacted_only",
        "correction_history": history,
        "related_evidence_url": related,
    }


def approved() -> dict[str, Any]:
    publication: dict[str, Any] = {
        "schema_id": reliability.SCHEMA_ID,
        "publication_state": "approved",
        "generated_at": "2026-08-26T11:00:00Z",
        "projection_sha256": DIGEST_C,
        "review_policy": {
            "public_delay_hours": 24,
            "status_max_age_hours": 24,
            "incident_detail_policy": "aggregate_redacted_only",
            "approved_by": ["owner", "security"],
            "reviewed_at": "2026-08-26T10:00:00Z",
            "expires_at": "2026-09-26T10:00:00Z",
            "source_policy_digest": DIGEST_C,
        },
        "records": [
            record("REL-001", "corrected-release", revision=2, stale=True, related="/evidence/"),
            record("REL-002", "current-release"),
        ],
    }
    publication["projection_sha256"] = reliability.projection_digest(publication)
    return publication


def redigest(publication: dict[str, Any]) -> dict[str, Any]:
    publication["projection_sha256"] = reliability.projection_digest(publication)
    return publication


def test_schema_disabled_and_approved_contracts() -> None:
    validator = Draft202012Validator(
        json.loads(SCHEMA.read_text(encoding="utf-8")), format_checker=FormatChecker()
    )
    disabled = json.loads(DISABLED.read_text(encoding="utf-8"))
    assert list(validator.iter_errors(disabled)) == []
    assert list(validator.iter_errors(approved())) == []
    assert reliability.validate_inputs(disabled, AT).publication == disabled


def test_approved_projection_renders_corrections_freshness_and_boundaries(tmp_path: Path) -> None:
    inputs = reliability.validate_inputs(approved(), AT)
    page = reliability.render_index(inputs)
    assert "Status check overdue" in page
    assert "Immutable correction history" in page
    assert "Inspect related evidence" in page
    assert "No public evidence record is linked" in page
    assert page.count('class="reliability-card"') == 0
    assert "reliability-card" in page
    assert "aggregate, redacted, non-exploit" in page
    assert reliability.stale(
        inputs.publication["records"][0], inputs.publication["review_policy"], AT
    )
    assert not reliability.stale(
        inputs.publication["records"][1], inputs.publication["review_policy"], AT
    )
    reliability.build(inputs, tmp_path)
    reliability.validate_output(inputs, tmp_path)
    assert reliability.expected_pages(inputs) == {
        Path("reliability/index.html"): (tmp_path / "reliability/index.html").read_text()
    }
    stale = tmp_path / "reliability/old/index.html"
    stale.parent.mkdir(parents=True)
    stale.write_text(reliability.MARKER, encoding="utf-8")
    reliability.build(inputs, tmp_path)
    assert not stale.exists()


@pytest.mark.parametrize("status", sorted(reliability.STATUSES))
def test_all_statuses_have_controlled_labels(status: str) -> None:
    label = reliability.status_label(status)
    assert status.title() in label
    assert "status-pill" in label


def test_disabled_output_is_explicit_and_exact(tmp_path: Path) -> None:
    inputs = reliability.validate_inputs(reliability.load_json(DISABLED), AT)
    html = reliability.render_index(inputs)
    assert "Publication disabled" in html
    assert "No reliability records" in html
    reliability.build(inputs, tmp_path)
    reliability.validate_output(inputs, tmp_path)
    (tmp_path / "reliability/index.html").write_text(
        f"{reliability.MARKER}\ndrift", encoding="utf-8"
    )
    with pytest.raises(reliability.ReliabilityError, match="differs from projection"):
        reliability.validate_output(inputs, tmp_path)
    (tmp_path / "reliability/index.html").unlink()
    with pytest.raises(reliability.ReliabilityError, match="route set differs"):
        reliability.validate_output(inputs, tmp_path)


def test_public_site_gate_crawls_ledger_and_rejects_boundary_drift(tmp_path: Path) -> None:
    assert validate_public_site(ROOT / "docs/site") == []
    site = tmp_path / "site"
    shutil.copytree(ROOT / "docs/site", site)
    page = site / "reliability/index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            "Silence or delay is not proof", "Delayed publication can be trusted"
        ),
        encoding="utf-8",
    )
    errors = validate_public_site(site)
    assert any("reliability boundary missing" in error for error in errors)


def mutate(path: tuple[Any, ...], value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(publication: dict[str, Any]) -> None:
        target: Any = publication
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    return apply


@pytest.mark.parametrize(
    ("change", "message", "refresh_digest"),
    [
        (lambda value: value.pop("schema_id"), "missing", False),
        (lambda value: value.update(extra=True), "extra", False),
        (mutate(("schema_id",), "wrong"), "unsupported schema", False),
        (mutate(("generated_at",), 1), "ISO date-time", False),
        (mutate(("generated_at",), "bad"), "invalid ISO", False),
        (mutate(("generated_at",), "2026-08-26T10:00:00"), "timezone", False),
        (mutate(("records",), "bad"), "up to 256", False),
        (mutate(("records",), [{}] * 257), "up to 256", False),
        (mutate(("publication_state",), "other"), "approved publication", False),
        (mutate(("records",), []), "approved publication", False),
        (mutate(("review_policy",), "bad"), "policy: expected object", False),
        (mutate(("review_policy", "public_delay_hours"), True), "expected 24..720", False),
        (mutate(("review_policy", "public_delay_hours"), 23), "expected 24..720", False),
        (mutate(("review_policy", "status_max_age_hours"), True), "expected 1..168", False),
        (mutate(("review_policy", "status_max_age_hours"), 169), "expected 1..168", False),
        (mutate(("review_policy", "incident_detail_policy"), "full"), "invalid", False),
        (mutate(("review_policy", "approved_by"), ["owner"]), "owner and security", False),
        (mutate(("review_policy", "reviewed_at"), "2026-08-27T10:00:00Z"), "future", False),
        (mutate(("review_policy", "expires_at"), "2026-08-26T09:00:00Z"), "expired", False),
        (mutate(("review_policy", "source_policy_digest"), "bad"), "expected sha256", False),
        (mutate(("projection_sha256",), DIGEST_A), "digest does not match", False),
        (mutate(("records", 0), "bad"), "expected object", True),
        (mutate(("records", 1, "record_id"), "REL-001"), "duplicate ID", True),
        (mutate(("records", 1, "slug"), "corrected-release"), "duplicate ID", True),
        (mutate(("records", 0, "record_id"), "REL-999"), "ascending", True),
        (lambda value: value["records"][0].pop("title"), "missing", True),
        (mutate(("records", 0, "slug"), "Bad slug"), "slug: invalid", True),
        (mutate(("records", 0, "title"), " "), "non-empty text", True),
        (mutate(("records", 0, "summary"), "/media/private"), "private", True),
        (mutate(("records", 0, "record_type"), "other"), "record_type", True),
        (mutate(("records", 0, "status"), "other"), "status: invalid", True),
        (mutate(("records", 0, "severity"), "critical"), "severity", True),
        (mutate(("records", 0, "reviewed_sources"), []), "1..16", True),
        (mutate(("records", 0, "reviewed_sources"), ["same", "same"]), "duplicates", True),
        (mutate(("records", 0, "source_digest"), "bad"), "expected sha256", True),
        (mutate(("records", 0, "revision"), True), "positive integer", True),
        (mutate(("records", 0, "revision"), 0), "positive integer", True),
        (mutate(("records", 0, "previous_revision_digest"), None), "inconsistent", True),
        (mutate(("records", 1, "previous_revision_digest"), DIGEST_A), "inconsistent", True),
        (mutate(("records", 0, "previous_revision_digest"), "bad"), "expected sha256", True),
        (mutate(("records", 0, "public_after"), "2026-08-24T09:00:00Z"), "delay", True),
        (mutate(("records", 0, "public_after"), "2026-08-27T09:00:00Z"), "delay", True),
        (mutate(("records", 0, "status_checked_at"), "2026-08-27T09:00:00Z"), "unordered", True),
        (mutate(("records", 0, "owner_approved"), False), "approvals", True),
        (mutate(("records", 0, "security_approved"), False), "approvals", True),
        (mutate(("records", 0, "public_data_class"), "private"), "data_class", True),
        (mutate(("records", 0, "incident_detail_policy"), "full"), "policy mismatch", True),
        (mutate(("records", 0, "correction_history"), []), "every prior revision", True),
        (mutate(("records", 0, "correction_history", 0), "bad"), "expected object", True),
        (
            lambda value: value["records"][0]["correction_history"][0].pop("summary"),
            "missing",
            True,
        ),
        (
            mutate(("records", 0, "correction_history", 0, "revision"), 2),
            "immutable sequence",
            True,
        ),
        (
            mutate(("records", 0, "correction_history", 0, "corrected_at"), "2026-08-27T09:00:00Z"),
            "later than review",
            True,
        ),
        (mutate(("records", 0, "correction_history", 0, "summary"), " "), "non-empty text", True),
        (
            mutate(("records", 0, "correction_history", 0, "supersedes_digest"), "bad"),
            "expected sha256",
            True,
        ),
        (
            mutate(("records", 0, "correction_history", 0, "supersedes_digest"), DIGEST_A),
            "must match",
            True,
        ),
        (mutate(("records", 0, "related_evidence_url"), "/private/"), "related_evidence_url", True),
    ],
)
def test_approved_projection_rejects_unsafe_or_inconsistent_input(
    change: Callable[[dict[str, Any]], None], message: str, refresh_digest: bool
) -> None:
    publication = approved()
    change(publication)
    if refresh_digest and isinstance(publication.get("records"), list):
        redigest(publication)
    with pytest.raises(reliability.ReliabilityError, match=message):
        reliability.validate_inputs(publication, AT)


def test_disabled_projection_rejects_any_approved_content() -> None:
    disabled = reliability.load_json(DISABLED)
    for key, value in (
        ("projection_sha256", DIGEST_A),
        ("review_policy", {}),
        ("records", [{}]),
    ):
        candidate = copy.deepcopy(disabled)
        candidate[key] = value
        with pytest.raises(reliability.ReliabilityError, match="disabled publication"):
            reliability.validate_inputs(candidate, AT)


def test_load_json_and_cli_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    array = tmp_path / "array.json"
    array.write_text("[]", encoding="utf-8")
    with pytest.raises(reliability.ReliabilityError, match="root must be an object"):
        reliability.load_json(array)

    publication = tmp_path / "publication.json"
    publication.write_text(DISABLED.read_text(encoding="utf-8"), encoding="utf-8")
    args = Namespace(publication=publication, at="2026-08-26T12:00:00Z")
    assert reliability.load_inputs(args).at == AT
    assert reliability.load_inputs(Namespace(publication=publication, at=None)).at.tzinfo == UTC

    site = tmp_path / "site"
    commands = [
        [
            "tool",
            "build",
            "--publication",
            str(publication),
            "--site",
            str(site),
            "--at",
            "2026-08-26T12:00:00Z",
        ],
        [
            "tool",
            "validate",
            "--publication",
            str(publication),
            "--site",
            str(site),
            "--at",
            "2026-08-26T12:00:00Z",
        ],
        ["tool", "self-test", "--publication", str(publication), "--at", "2026-08-26T12:00:00Z"],
    ]
    for argv in commands:
        monkeypatch.setattr(sys, "argv", argv)
        assert reliability.main() == 0
    publication.write_text("{", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["tool", "validate", "--publication", str(publication), "--site", str(site)],
    )
    assert reliability.main() == 1

    publication.write_text(DISABLED.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["tool", "self-test", "--publication", str(publication), "--at", "2026-08-26T12:00:00Z"],
    )
    with pytest.raises(SystemExit, match="0"):
        runpy.run_path(str(ROOT / "tools/public_reliability_site.py"), run_name="__main__")
