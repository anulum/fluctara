# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every accepted OSV finding carries a reason and a near review date

"""osv-scanner.toml accepts a finding only with a reason and a review date at most 183 days ahead.

The CI security job passes this file to OSV-Scanner. An acceptance without a reason hides a
decision; one without an end date never comes back for review. The workflow must pass the file,
or OSV-Scanner would look for it beside each lockfile and apply none of it.
"""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[2]
CONFIG = ROOT / "osv-scanner.toml"
ADVISORY = re.compile(
    r"^(RUSTSEC-\d{4}-\d{4}|GHSA(-[23456789cfghjmpqrvwx]{4}){3}|PYSEC-\d{4}-\d+)$"
)


def test_each_accepted_finding_has_a_reason_and_a_near_review_date() -> None:
    """Every entry names one advisory, explains itself, and expires within 183 days."""
    entries = tomllib.loads(CONFIG.read_text(encoding="utf-8")).get("IgnoredVulns", [])
    assert entries, "osv-scanner.toml lists the accepted findings."
    today = dt.datetime.now(dt.UTC).date()
    for entry in entries:
        assert set(entry) == {"id", "effectiveUntil", "reason"}, entry
        assert ADVISORY.match(entry["id"]), entry["id"]
        assert len(entry["reason"]) >= 80, entry["id"]
        until = entry["effectiveUntil"]
        assert isinstance(until, dt.date), entry["id"]
        assert today < until <= today + dt.timedelta(days=183), (entry["id"], until)
    ids = [entry["id"] for entry in entries]
    assert len(ids) == len(set(ids)), ids


def test_the_security_workflow_passes_the_config_to_the_scanner() -> None:
    """The scan step names this file, so its acceptances apply to every lockfile and SBOM."""
    workflow = (ROOT / ".github/workflows/ci-security.yml").read_text(encoding="utf-8")
    assert 'osv-scanner" scan source --config osv-scanner.toml -r .' in workflow
