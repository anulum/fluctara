# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Creator Programme Pipeline CLI Integration Tests
"""Exercise the complete local creator lifecycle through real CLI processes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.fixtures.creator_pipeline_test_support import (
    create_creator_pipeline_fixture,
    write_creator_record,
)

REPOSITORY_ROOT = Path(__file__).parents[2]
CLI = REPOSITORY_ROOT / "tools" / "creator_programme_pipeline.py"


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(REPOSITORY_ROOT / "src")
    return subprocess.run(
        [sys.executable, str(CLI), *arguments],
        cwd=REPOSITORY_ROOT,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def test_cli_reviews_verifies_reconciles_and_withdraws_real_candidate(tmp_path: Path) -> None:
    fixture = create_creator_pipeline_fixture(tmp_path)
    submission_path = tmp_path / "submission.json"
    rights_review_path = tmp_path / "rights-review.json"
    programme_review_path = tmp_path / "programme-review.json"
    write_creator_record(submission_path, fixture.submission)
    write_creator_record(rights_review_path, fixture.rights_review)
    write_creator_record(programme_review_path, fixture.programme_review)

    receipt_path = tmp_path / "receipts" / "accepted.json"
    reviewed = _run(
        "review",
        "--receipt-id",
        "receipt.cli.accepted",
        "--recorded-at",
        "2026-08-26T03:22:00+00:00",
        "--submission",
        str(submission_path),
        "--intake-root",
        str(fixture.intake_root),
        "--candidate",
        str(fixture.candidate_dir),
        "--rights-review",
        str(rights_review_path),
        "--programme-review",
        str(programme_review_path),
        "--output",
        str(receipt_path),
    )
    assert reviewed.returncode == 0, reviewed.stderr
    receipt = json.loads(reviewed.stdout)
    assert receipt["status"] == "accepted_local"
    assert receipt["state"] == "candidate_not_published"
    assert receipt["publication_authorized"] is False
    assert receipt["payment_executed"] is False
    assert json.loads(receipt_path.read_text()) == receipt

    verified = _run("verify", "--receipt", str(receipt_path))
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout) == receipt

    reconciled = _run(
        "reconcile",
        "--receipt",
        str(receipt_path),
        "--statement-id",
        "statement.cli.1",
        "--currency",
        "CHF",
        "--royalty-pool-minor",
        "101",
    )
    assert reconciled.returncode == 0, reconciled.stderr
    reconciliation = json.loads(reconciled.stdout)
    assert [item["amount_minor"] for item in reconciliation["allocations"]] == [61, 40]
    assert reconciliation["payment_executed"] is False

    withdrawn_path = tmp_path / "receipts" / "withdrawn.json"
    withdrawn = _run(
        "withdraw",
        "--receipt-id",
        "receipt.cli.withdrawn",
        "--recorded-at",
        "2026-08-26T03:23:00+00:00",
        "--previous-receipt",
        str(receipt_path),
        "--candidate",
        str(fixture.candidate_dir),
        "--actor-id",
        "reviewer.withdrawal",
        "--reason",
        "rights holder requested withdrawal",
        "--output",
        str(withdrawn_path),
    )
    assert withdrawn.returncode == 0, withdrawn.stderr
    withdrawal = json.loads(withdrawn.stdout)
    assert withdrawal["status"] == "withdrawn"
    assert withdrawal["previous_receipt_sha256"] == receipt["receipt_sha256"]

    tampered = json.loads(submission_path.read_text())
    tampered["creator_id"] = "creator.tampered"
    submission_path.write_text(json.dumps(tampered))
    rejected = _run(
        "review",
        "--receipt-id",
        "receipt.cli.rejected",
        "--recorded-at",
        "2026-08-26T03:22:00+00:00",
        "--submission",
        str(submission_path),
        "--intake-root",
        str(fixture.intake_root),
        "--candidate",
        str(fixture.candidate_dir),
        "--rights-review",
        str(rights_review_path),
        "--programme-review",
        str(programme_review_path),
        "--output",
        str(tmp_path / "never-created.json"),
    )
    assert rejected.returncode != 0
    assert "creator submission is unreadable or invalid" in rejected.stderr
