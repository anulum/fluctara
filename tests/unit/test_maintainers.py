# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The maintainers file states the real bus factor and links only existing files

"""MAINTAINERS.md agrees with the governance it summarises and links nothing that is missing."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
TEXT = (ROOT / "MAINTAINERS.md").read_text(encoding="utf-8")


def test_the_bus_factor_is_stated_and_matches_the_governance() -> None:
    """One maintainer in the table, a bus factor of 1, and a sole maintainer in the governance."""
    rows = [line for line in TEXT.splitlines() if line.startswith("| ") and "ORCID" in line]
    assert len(rows) == 1, rows
    assert "The bus factor is **1**." in TEXT
    governance = (ROOT / "GOVERNANCE.md").read_text(encoding="utf-8")
    assert "sole maintainer" in governance


def test_the_code_owner_is_the_listed_maintainer_account() -> None:
    """CODEOWNERS names the account the table lists, and nobody else."""
    owners = {
        token
        for line in (ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
        for token in line.split()[1:]
    }
    assert owners == {"@anulum"}
    assert "[@anulum](https://github.com/anulum)" in TEXT


def test_every_linked_file_exists() -> None:
    """Each relative link and each path named in backticks is a file of the repository."""
    links = re.findall(r"\]\(([^)#:]+)\)", TEXT)
    paths = re.findall(r"`((?:[\w.-]+/)*[\w.-]+\.(?:json|md|yml|lock|txt))`", TEXT)
    assert links and paths
    for name in links + paths:
        candidates = sorted(ROOT.glob(name)) if "*" in name else [ROOT / name]
        assert any(candidate.is_file() for candidate in candidates), name
