# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The OSPS Baseline record covers every level 3 requirement
"""Keep the baseline record complete, consistent with its summary and linked to real files."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

RECORD = Path(__file__).resolve().parents[2] / "docs" / "trust" / "osps-baseline.md"
ROW = re.compile(r"^\| OSPS-(?P<id>[A-Z]{2}-\d\d\.\d\d) \| (?P<status>[A-Za-z ]+) \| .+ \|$")
LEVEL_3 = [
    "AC-01.01",
    "AC-02.01",
    "AC-03.01",
    "AC-03.02",
    "AC-04.01",
    "AC-04.02",
    "BR-01.01",
    "BR-01.03",
    "BR-01.04",
    "BR-02.01",
    "BR-02.02",
    "BR-03.01",
    "BR-03.02",
    "BR-04.01",
    "BR-05.01",
    "BR-06.01",
    "BR-07.02",
    "DO-01.01",
    "DO-02.01",
    "DO-03.01",
    "DO-03.02",
    "DO-04.01",
    "DO-05.01",
    "DO-06.01",
    "DO-07.01",
    "GV-01.01",
    "GV-01.02",
    "GV-02.01",
    "GV-03.01",
    "GV-03.02",
    "GV-04.01",
    "LE-01.01",
    "LE-02.01",
    "LE-02.02",
    "LE-03.01",
    "LE-03.02",
    "QA-01.01",
    "QA-01.02",
    "QA-02.01",
    "QA-02.02",
    "QA-03.01",
    "QA-04.01",
    "QA-04.02",
    "QA-05.01",
    "QA-05.02",
    "QA-06.01",
    "QA-06.02",
    "QA-06.03",
    "QA-07.01",
    "SA-01.01",
    "SA-02.01",
    "SA-03.01",
    "SA-03.02",
    "VM-01.01",
    "VM-03.01",
    "VM-04.01",
    "VM-04.02",
    "VM-05.01",
    "VM-05.02",
    "VM-05.03",
    "VM-06.01",
    "VM-06.02",
]
"""Requirements that release v2026.08.28 applies at maturity level 3, retired ones left out."""


def _statuses() -> dict[str, str]:
    """Return the recorded status of each requirement, refusing a repeated one."""
    rows = [match for line in RECORD.read_text("utf-8").splitlines() if (match := ROW.match(line))]
    statuses = {row["id"]: row["status"] for row in rows}
    assert len(statuses) == len(rows)
    return statuses


def test_every_level_3_requirement_has_one_known_status() -> None:
    """A missing, additional or unclassified requirement fails."""
    statuses = _statuses()
    assert sorted(statuses) == LEVEL_3
    assert set(statuses.values()) <= {"Met", "Partial", "Not met", "Unconfirmed"}


def test_the_summary_states_the_counts_of_the_table() -> None:
    """The introduction may not claim more than the rows show."""
    counts = Counter(_statuses().values())
    summary = " ".join(RECORD.read_text("utf-8").split())
    assert (
        f"{counts['Not met']} of {len(LEVEL_3)} requirements are not met, "
        f"{counts['Partial']} are partly met" in summary
    )
    assert f"{counts['Met']} are met." in summary
    assert "does not conform to level 3" in summary


def test_every_linked_document_exists() -> None:
    """Evidence that moved or was deleted fails instead of leaving a dead link."""
    links = re.findall(r"\]\((?!https?://)([^)#]+)", RECORD.read_text("utf-8"))
    assert links
    missing = [link for link in links if not (RECORD.parent / link).resolve().is_file()]
    assert missing == []
