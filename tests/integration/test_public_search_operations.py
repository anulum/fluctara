# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public search operations integration tests
"""Exercise the production registry, built site, dashboard, and privacy controls."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import cast

import pytest
from tools import public_search_operations as operations

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def registered_page_count() -> int:
    """Count the pages the production registry declares.

    Pinning this to a literal made the summary assertion break every time a page
    was legitimately added, which says nothing about whether the tool works.
    """

    registry, _, _ = production_inputs()
    return len(cast(list[object], registry["pages"]))


def alerted_and_due_pages(dashboard: dict[str, object]) -> tuple[set[str], set[str]]:
    """Return the page ids the dashboard alerts on and the ids it marks due.

    These are produced by one pass over the same registry, so they must agree.
    Comparing them checks the property the alert list exists to carry instead of
    asserting how many pages happen to be overdue on a chosen date.
    """

    alerts = cast(list[dict[str, object]], dashboard["alerts"])
    review = cast(list[dict[str, object]], dashboard["editorial_review"])
    return (
        {cast(str, alert["page_id"]) for alert in alerts},
        {cast(str, row["page_id"]) for row in review if row["status"] == "due"},
    )


def run_tool(*arguments: str) -> subprocess.CompletedProcess[str]:
    """Run the production search-operations CLI from its repository root."""

    return subprocess.run(
        [sys.executable, "-m", "tools.public_search_operations", *arguments],
        cwd=REPOSITORY_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )


def test_production_zero_data_dashboard_separates_evidence_classes(tmp_path: Path) -> None:
    """The real tracked inputs must produce an explicit zero-data dashboard."""

    output = tmp_path / "dashboard.json"
    result = run_tool("dashboard", "--output", str(output))

    assert result.returncode == 0, result.stderr
    dashboard = cast(dict[str, object], json.loads(output.read_text(encoding="utf-8")))
    assert dashboard["mode"] == "zero_data"
    assert dashboard["measurement_state"] == "disabled"
    observed = cast(dict[str, object], dashboard["observed_conversions"])
    inferred = cast(dict[str, object], dashboard["inferred_conversions"])
    assert observed == {"evidence_class": "observed", "rows": [], "total_count": 0}
    assert inferred["evidence_class"] == "inferred"
    assert inferred["rows"] == []
    assert len(cast(list[object], dashboard["monitoring"])) == 6


def test_production_validation_and_negative_controls_are_executable() -> None:
    """The CLI must validate the built site and reject every embedded bad fixture."""

    validation = run_tool("validate")
    self_test = run_tool("self-test")

    assert validation.returncode == 0, validation.stderr
    expected_summary = f"{registered_page_count()} pages, 4 events, 6 monitors; mode=zero_data"
    assert expected_summary in validation.stdout
    assert self_test.returncode == 0, self_test.stderr
    assert "4 privacy/evidence negative controls rejected" in self_test.stdout


def production_inputs() -> tuple[operations.Table, operations.Table, str]:
    """Load tracked inputs used by the public deployment gate."""

    registry = operations.load_toml(REPOSITORY_ROOT / operations.DEFAULT_REGISTRY)
    observations = operations.load_toml(REPOSITORY_ROOT / operations.DEFAULT_OBSERVATIONS)
    runbook = (REPOSITORY_ROOT / operations.DEFAULT_RUNBOOK).read_text(encoding="utf-8")
    return registry, observations, runbook


def registry_errors(registry: operations.Table, runbook: str) -> list[str]:
    """Validate a registry copy against the real built site and return findings."""

    errors: list[str] = []
    operations.validate_registry(registry, REPOSITORY_ROOT / "docs/site", runbook, errors)
    return errors


def test_table_and_identifier_shape_failures_are_closed() -> None:
    """Malformed arrays, non-tables, empty strings, and duplicate IDs must fail."""

    errors: list[str] = []
    assert operations.table_array({}, "rows", errors) == []
    assert operations.table_array({"rows": ["bad", {"id": "same"}]}, "rows", errors) == [
        {"id": "same"}
    ]
    assert operations.required_string({}, "owner", "row", errors) == ""
    assert operations.unique_ids([{"id": "same"}, {"id": "same"}], "rows", errors) == {"same"}
    assert errors == [
        "rows: expected an array",
        "rows[0]: expected a table",
        "row.owner: expected a non-empty string",
        "rows: duplicate id",
    ]


def test_registry_rejects_metadata_page_event_service_and_monitor_drift() -> None:
    """Copies of the production registry must fail on every governed drift class."""

    registry, _, runbook = production_inputs()
    cases: list[tuple[str, operations.Table]] = []

    for key, value, finding in (
        ("schema_version", "bad", "registry.schema_version"),
        ("site_base_url", "https://invalid.example", "registry.site_base_url"),
        ("measurement_state", "enabled", "registry.measurement_state"),
        ("experiments", [{"id": "unapproved"}], "registry.experiments"),
        ("allowed_observation_dimensions", ["user_id"], "allowed_observation_dimensions"),
        ("allowed_observation_sources", ["raw_export"], "allowed_observation_sources"),
        ("prohibited_join_classes", [], "prohibited_join_classes"),
        ("operator_owner", "", "operator_owner"),
        ("runbook", "unexpected.md", "registry.runbook"),
    ):
        fixture: operations.Table = copy.deepcopy(registry)
        fixture[key] = value
        cases.append((finding, fixture))

    page_mutations: list[tuple[str, str, object]] = [
        ("query_groups", "query_groups", []),
        ("last_reviewed", "last_reviewed", "2026-08-01"),
        ("review_interval_days", "review_interval_days", 0),
        ("indexable", "indexable", "yes"),
        ("content_owner", "content_owner", ""),
    ]
    for page_finding, page_key, page_value in page_mutations:
        fixture = copy.deepcopy(registry)
        page: operations.Table = cast(list[operations.Table], fixture["pages"])[0]
        page[page_key] = page_value
        cases.append((page_finding, fixture))

    duplicate_path = copy.deepcopy(registry)
    duplicate_pages = cast(list[operations.Table], duplicate_path["pages"])
    duplicate_pages[1]["path"] = duplicate_pages[0]["path"]
    cases.append(("duplicate path", duplicate_path))

    missing_page = copy.deepcopy(registry)
    cast(list[operations.Table], missing_page["pages"]).pop()
    cases.append(("registry/site mismatch", missing_page))

    bad_purpose = copy.deepcopy(registry)
    cast(list[operations.Table], bad_purpose["events"])[0]["consent_purpose"] = "profiling"
    cases.append(("unexpected purpose", bad_purpose))

    bad_event_state = copy.deepcopy(registry)
    cast(list[operations.Table], bad_event_state["events"])[0]["state"] = "active"
    cases.append(("unexpected event state", bad_event_state))

    missing_event = copy.deepcopy(registry)
    cast(list[operations.Table], missing_event["events"]).pop(0)
    cases.append(("unregistered values", missing_event))

    wrong_event_state = copy.deepcopy(registry)
    cast(list[operations.Table], wrong_event_state["events"])[0]["state"] = "release_gated"
    cases.append(("ephemeral seam mismatch", wrong_event_state))

    # Removing a service must be caught for each service the rule actually
    # protects, addressed by id. A positional `.pop()` only happened to remove a
    # required service while the registry held exactly Google and Bing; once
    # IndexNow, Yandex, and Seznam were registered it removed an optional one
    # and the control stopped proving anything.
    for required_id in ("google-search-console", "bing-webmaster-tools"):
        missing_service = copy.deepcopy(registry)
        missing_service["search_services"] = [
            service
            for service in cast(list[operations.Table], missing_service["search_services"])
            if service["id"] != required_id
        ]
        cases.append(("Google and Bing", missing_service))

    bad_authority = copy.deepcopy(registry)
    cast(list[operations.Table], bad_authority["search_services"])[0]["external_action"] = (
        "No boundary"
    )
    cases.append(("owner boundary", bad_authority))

    missing_monitor = copy.deepcopy(registry)
    cast(list[operations.Table], missing_monitor["monitors"]).pop()
    cases.append(("monitoring surfaces", missing_monitor))

    bad_anchor = copy.deepcopy(registry)
    cast(list[operations.Table], bad_anchor["monitors"])[0]["runbook_anchor"] = "absent"
    cases.append(("anchor is absent", bad_anchor))

    for finding, fixture in cases:
        assert any(finding in error for error in registry_errors(fixture, runbook)), finding


def test_registry_rejects_broken_site_and_event_seam(tmp_path: Path) -> None:
    """The production registry must fail against broken built-site copies."""

    registry, _, runbook = production_inputs()
    errors: list[str] = []
    operations.validate_registry(registry, tmp_path / "missing-site", runbook, errors)
    assert any("site SEO validation failed" in error for error in errors)

    site = tmp_path / "site"
    shutil.copytree(REPOSITORY_ROOT / "docs/site", site)
    script = site / "js/main.js"
    script.write_text(
        script.read_text(encoding="utf-8").replace("measurementState: 'disabled'", ""),
        encoding="utf-8",
    )
    errors = []
    operations.validate_registry(registry, site, runbook, errors)
    assert any("event seam: missing" in error for error in errors)


def test_observation_contract_accepts_aggregate_rows_and_rejects_drift() -> None:
    """Observed aggregates and bounded inference must remain separate and exact."""

    _, observations, _ = production_inputs()
    page_ids = {"home"}
    event_ids = {"open-app"}
    sources = {"approved_first_party_daily_aggregate"}
    valid = copy.deepcopy(observations)
    valid["source_state"] = "aggregate_data"
    valid["observed"] = [
        {
            "day": date(2026, 8, 8),
            "page_id": "home",
            "event_id": "open-app",
            "count": 3,
            "source": "approved_first_party_daily_aggregate",
        }
    ]
    valid["inferred"] = [
        {
            "metric_id": "estimated-completion",
            "method": "bounded ratio",
            "value": 0.5,
            "lower": 0.2,
            "upper": 0.8,
            "caveat": "Not an observed completion.",
        }
    ]
    errors: list[str] = []
    assert operations.validate_observations(valid, page_ids, event_ids, sources, errors) == date(
        2026, 8, 8
    )
    assert errors == []

    cases: list[tuple[str, operations.Table]] = []
    for key, value, finding in (
        ("extra", "forbidden", "unregistered top-level"),
        ("schema_version", "bad", "unsupported value"),
        ("as_of", "bad", "expected a TOML date"),
        ("source_state", "zero_data", "expected aggregate_data"),
    ):
        fixture = copy.deepcopy(valid)
        fixture[key] = value
        cases.append((finding, fixture))

    observed_mutations: list[tuple[str, str, object]] = [
        ("exact aggregate fields", "user_id", "forbidden"),
        ("date not later", "day", date(2026, 8, 9)),
        ("unregistered page", "page_id", "unknown"),
        ("unregistered event", "event_id", "unknown"),
        ("non-negative integer", "count", -1),
        ("unregistered aggregate source", "source", "raw_export"),
    ]
    for observed_finding, observed_key, observed_value in observed_mutations:
        fixture = copy.deepcopy(valid)
        row: operations.Table = cast(list[operations.Table], fixture["observed"])[0]
        row[observed_key] = observed_value
        cases.append((observed_finding, fixture))

    bad_inference = copy.deepcopy(valid)
    cast(list[operations.Table], bad_inference["inferred"])[0].pop("caveat")
    cases.append(("exact inference fields", bad_inference))

    bad_number = copy.deepcopy(valid)
    cast(list[operations.Table], bad_number["inferred"])[0]["value"] = "unknown"
    cases.append(("expected a number", bad_number))

    for finding, fixture in cases:
        errors = []
        operations.validate_observations(fixture, page_ids, event_ids, sources, errors)
        assert any(finding in error for error in errors), finding


def test_dashboard_reports_aggregate_totals_and_due_content() -> None:
    """A later aggregate snapshot must report counts and owned decay alerts."""

    validated = operations.validate_inputs(
        REPOSITORY_ROOT / operations.DEFAULT_REGISTRY,
        REPOSITORY_ROOT / operations.DEFAULT_OBSERVATIONS,
        REPOSITORY_ROOT / operations.DEFAULT_SITE,
        REPOSITORY_ROOT / operations.DEFAULT_RUNBOOK,
    )
    current_dashboard = operations.render_dashboard(validated)
    assert current_dashboard["mode"] == "zero_data"
    assert current_dashboard["alerts"] == []
    assert operations.render_dashboard(replace(validated, as_of=date(2026, 12, 3)))["alerts"] == []
    assert operations.render_dashboard(replace(validated, as_of=date(2026, 12, 4)))["alerts"] == []

    observations = copy.deepcopy(validated.observations)
    observations["source_state"] = "aggregate_data"
    observations["observed"] = [
        {
            "day": date(2026, 8, 8),
            "page_id": "home",
            "event_id": "open-app",
            "count": 3,
            "source": "approved_first_party_daily_aggregate",
        }
    ]
    editorial_due = max(
        cast(date, page["last_reviewed"]) + timedelta(days=cast(int, page["review_interval_days"]))
        for page in validated.pages
        if page["content_owner"] == "FLUCTARA editorial owner"
    )
    dashboard = operations.render_dashboard(
        replace(validated, observations=observations, as_of=editorial_due)
    )

    assert dashboard["mode"] == "aggregate_data"
    observed = cast(dict[str, object], dashboard["observed_conversions"])
    assert observed["total_count"] == 3
    alerts = cast(list[dict[str, object]], dashboard["alerts"])
    alerted, due = alerted_and_due_pages(dashboard)
    assert alerted == due
    assert alerted, "the chosen as_of date must leave at least one page overdue"
    assert len(alerts) == len(alerted)
    assert {alert["owner"] for alert in alerts} >= {"FLUCTARA editorial owner"}


def test_validate_inputs_raises_for_invalid_tracked_format(tmp_path: Path) -> None:
    """A schema-drifted observation file must fail the full production loader."""

    source = REPOSITORY_ROOT / operations.DEFAULT_OBSERVATIONS
    invalid = tmp_path / "invalid-observations.toml"
    invalid.write_text(
        source.read_text(encoding="utf-8").replace(operations.OBSERVATION_SCHEMA, "invalid"),
        encoding="utf-8",
    )
    with pytest.raises(operations.OperationsError, match="unsupported value"):
        operations.validate_inputs(
            REPOSITORY_ROOT / operations.DEFAULT_REGISTRY,
            invalid,
            REPOSITORY_ROOT / operations.DEFAULT_SITE,
            REPOSITORY_ROOT / operations.DEFAULT_RUNBOOK,
        )


def test_embedded_controls_and_cli_paths(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Embedded controls and every CLI result path must execute directly."""

    monkeypatch.chdir(REPOSITORY_ROOT)
    registry, observations, runbook = production_inputs()
    assert (
        operations.run_self_test(
            registry,
            observations,
            REPOSITORY_ROOT / operations.DEFAULT_SITE,
            runbook,
        )
        == 0
    )

    monkeypatch.setattr(sys, "argv", ["public_search_operations", "validate"])
    assert operations.main() == 0

    monkeypatch.setattr(sys, "argv", ["public_search_operations", "self-test"])
    assert operations.main() == 0

    output = tmp_path / "nested" / "dashboard.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "public_search_operations",
            "dashboard",
            "--as-of",
            "2027-01-01",
            "--output",
            str(output),
        ],
    )
    assert operations.main() == 0
    assert output.is_file()
    written = cast(dict[str, object], json.loads(output.read_text(encoding="utf-8")))
    assert written["as_of"] == "2027-01-01"
    written_alerted, written_due = alerted_and_due_pages(written)
    assert written_alerted == written_due
    assert len(cast(list[object], written["alerts"])) == len(written_alerted)

    monkeypatch.setattr(
        sys,
        "argv",
        ["public_search_operations", "validate", "--registry", "/definitely/missing.toml"],
    )
    assert operations.main() == 1

    monkeypatch.setattr(sys, "argv", ["public_search_operations", "dashboard"])
    assert operations.main() == 2
