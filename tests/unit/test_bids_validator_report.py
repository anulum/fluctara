# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Archived BIDS validator reports
"""Read legacy and schema reports with the exit status of the validation command."""

from __future__ import annotations

import json

import pytest

from fluctara.research import parse_official_bids_validator_report


def test_the_validator_report_is_found_after_other_json_objects() -> None:
    """Read the issue list after a warning and a progress message."""
    output = (
        'preamble warning\n{"progress": 1}\n{"issues": {"errors": [{"key": "X", "reason": "bad"}]}}'
    )
    assert parse_official_bids_validator_report(output, returncode=1) == (
        "Official bids-validator [X]: bad",
    )


def test_legacy_report_keeps_diagnostics_with_or_without_an_issue_key() -> None:
    """Keep both structured and free-text errors, including with exit status zero."""
    issue = {
        "key": "EEG_SIDECAR_MISSING_SOFTWARE_FILTERS",
        "reason": "SoftwareFilters is required.",
    }
    output = json.dumps({"issues": {"errors": [issue, "raw string error"], "warnings": []}})
    assert parse_official_bids_validator_report(output) == (
        "Official bids-validator [EEG_SIDECAR_MISSING_SOFTWARE_FILTERS]: "
        "SoftwareFilters is required.",
        "Official bids-validator: raw string error",
    )


def test_schema_report_preserves_location_and_code_message() -> None:
    """Read the schema issue list, including errors with the default severity."""
    report = {
        "issues": {
            "issues": [
                {"code": "JSON_KEY_RECOMMENDED", "severity": "warning"},
                {
                    "code": "NOT_INCLUDED",
                    "severity": "error",
                    "location": "/sub-01/eyetrack/sub-01_task-t_eyetrack.tsv.gz",
                    "issueMessage": "Invalid filename.",
                },
                {"code": "HED_ERROR"},
            ],
            "codeMessages": {"HED_ERROR": "Invalid HED tag."},
        }
    }
    assert parse_official_bids_validator_report(json.dumps(report, indent=2), returncode=16) == (
        "Official bids-validator [NOT_INCLUDED]: "
        "/sub-01/eyetrack/sub-01_task-t_eyetrack.tsv.gz: Invalid filename.",
        "Official bids-validator [HED_ERROR]: Invalid HED tag.",
    )


@pytest.mark.parametrize(
    "output",
    [
        '{"issues":{"errors":[],"warnings":[]}}',
        '{"issues":{"issues":[]}}',
        '{"issues":{"issues":[{"code":"HED_WARNING","severity":"warning"},'
        '{"code":"NO_AUTHORS","severity":"ignore"}]}}',
    ],
)
def test_a_clean_report_requires_a_successful_exit(output: str) -> None:
    """A command failure cannot be cleared by an empty or warnings-only report."""
    assert parse_official_bids_validator_report(output) == ()
    assert parse_official_bids_validator_report(output, returncode=2) == (
        "Official bids-validator failed (rc=2): No validation errors reported.",
    )


@pytest.mark.parametrize(
    "issues",
    [
        None,
        [],
        {},
        {"warnings": []},
        {"errors": {}},
        {"issues": "not a list"},
        {"issues": [None]},
        {"issues": [{"code": "FILES", "severity": "unknown"}]},
        {"issues": [{"severity": "warning"}]},
        {"issues": [{"code": " ", "severity": "ignore"}]},
        {"errors": [], "issues": None},
        {"errors": False, "issues": []},
    ],
)
def test_unreadable_issues_cannot_pass_validation(issues: object) -> None:
    """Require a recognised list even when the process returned success."""
    output = json.dumps({"issues": issues})
    assert parse_official_bids_validator_report(output) == (
        "Official bids-validator failed (rc=0): Invalid issue list in JSON report.",
    )


@pytest.mark.parametrize(
    "output",
    [
        "",
        "not json {broken",
        '{"partial":{"issues":{"errors":[]}}',
        '{"issues":{"errors":["failure"],"errors":[]}}',
        '{"issues":{"errors":["failure"]},"issues":{"errors":[]}}',
        '{"issues":' + "[" * 2500,
        '{"status":"done"}',
        '{"issues":{"errors":[]}}\n{"issues":{"errors":["another run"]}}',
    ],
)
def test_json_output_without_a_report_is_a_failed_run(output: str) -> None:
    """Missing, malformed and ambiguous reports all fail validation."""
    assert parse_official_bids_validator_report(output) == (
        "Official bids-validator failed (rc=0): "
        "Official bids-validator did not emit a parseable JSON report.",
    )
