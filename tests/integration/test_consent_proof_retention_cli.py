# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — The consent-proof retention sweep through the real command-line entry point
"""``fluctara ops consent-proof-retention`` deletes only the proofs past their three years."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from fluctara.cli import main
from fluctara.privacy.consent_proof import ConsentProof
from fluctara.privacy.rights import RightsJobStore


def test_the_sweep_deletes_expired_proofs_and_prints_only_the_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A proof kept four years ago goes; one kept last month stays; the output is a count."""
    path = tmp_path / "rights.db"
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(path))
    proof = ConsentProof("CMP-MAIL", "marketing", "abc", True, "2022-01-01T00:00:00+00:00")
    old = RightsJobStore(str(path), clock=lambda: datetime(2022, 6, 1, tzinfo=UTC))
    old.retain_consent_proofs("former-account", "job-old", [proof])
    old.close()
    recent = RightsJobStore(str(path), clock=lambda: datetime.now(UTC))
    recent.retain_consent_proofs("recent-account", "job-new", [proof])
    recent.close()

    assert main(["ops", "consent-proof-retention"]) == 0
    assert capsys.readouterr().out.strip() == "Consent proofs past their retention deleted: 1"
    assert main(["ops", "consent-proof-retention"]) == 0
    assert capsys.readouterr().out.strip() == "Consent proofs past their retention deleted: 0"

    check = RightsJobStore(str(path))
    assert check.consent_proofs("former-account") == []
    assert len(check.consent_proofs("recent-account")) == 1
    check.close()
