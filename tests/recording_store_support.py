# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Isolated recording and consent files
"""Scope process-wide recording routes and their decision journal to a single test."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.api.v1.sessions import get_store, set_store
from fluctara.db.sessions import SessionStore


@contextmanager
def recording_files(directory: Path, store: SessionStore) -> Iterator[None]:
    """Restore the previous recording store and paths before the caller closes its store."""
    previous = get_store()
    paths = {
        "FLUCTARA_DB_PATH": str(directory / "fluctara.db"),
        "FLUCTARA_RIGHTS_DB_PATH": str(directory / "rights.db"),
    }
    saved = {key: os.environ.get(key) for key in paths}
    try:
        os.environ.update(paths)
        set_store(store)
        yield
    finally:
        set_store(previous)
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        reset_rights_store()
