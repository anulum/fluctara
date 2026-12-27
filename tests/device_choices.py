# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Isolated device consent decisions
"""Scope the decision journal shared by the device interfaces to one test."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.privacy.registry import notice_version_for
from fluctara.privacy.rights import RightsJobStore


@contextmanager
def device_choices(journal: Path | Literal[":memory:"]) -> Iterator[RightsJobStore]:
    """Keep a choice from one account scenario out of subsequent tests."""
    key = "FLUCTARA_RIGHTS_DB_PATH"
    previous = os.environ.get(key)
    try:
        reset_rights_store()
        os.environ[key] = str(journal)
        yield get_rights_store()
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous
        reset_rights_store()


def record_biometric_choice(store: RightsJobStore, owner: str, *, granted: bool) -> None:
    """Record the current collection decision in the isolated rights journal."""
    store.record_grant(
        owner,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=granted,
        decision_code="test.granted" if granted else "test.withdrawn",
    )
