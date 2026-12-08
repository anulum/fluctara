# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secret-free PHI key readiness probe
"""Read-only local check of PHI key presence and one existing sealed-row decrypt.

Run this only inside the same environment as the intended service instance. A successful
result proves that *this process* can decrypt one row from *this database*; it does not
prove that another instance has the key, that backups retain it, or that plaintext legacy
rows have been migrated. Output never contains the key, a database URL, or row content.
This tool changes neither application configuration nor stored data.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from fluctara import config
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import unseal

_SEALED_ROW = text("SELECT data_json FROM generic_store WHERE data_json LIKE 'phi1:%' LIMIT 1")


def _database_url() -> URL | None:
    """Resolve only an explicitly configured ORM database, never the dev default.

    Returns
    -------
    URL or None
        The service's explicit URL, or ``None`` when no database was configured.
    """
    raw = os.environ.get("FLUCTARA_DB_URL")
    if raw:
        return make_url(raw)
    path = os.environ.get("FLUCTARA_ORM_DB_PATH")
    if path:
        return make_url(sqlite_url_for_path(path))
    return None


def _sealed_sample(url: URL) -> str | None:
    """Read one sealed payload with a database-enforced read-only connection.

    Parameters
    ----------
    url : URL
        The explicit service database location. This probe is qualified only
        for the file-backed SQLite store exercised by its integration tests.

    Returns
    -------
    str or None
        One ciphertext string, or ``None`` when no sealed row exists.

    Raises
    ------
    ValueError
        If the database location or dialect cannot be checked safely.
    """
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise ValueError("a qualified file-backed SQLite database is required")
    path = Path(url.database).resolve()
    if not path.is_file():
        raise ValueError("the configured SQLite database does not exist")
    readonly = f"file:{quote(str(path))}?mode=ro"
    engine = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(readonly, uri=True),
    )
    try:
        with engine.connect() as connection:
            row = connection.execute(_SEALED_ROW).first()
            return str(row[0]) if row is not None else None
    finally:
        engine.dispose()


def main() -> int:
    """Print a fixed, secret-free outcome and return a readiness code.

    Returns
    -------
    int
        ``0`` if one existing sealed row decrypts in this process, ``1`` for a
        confirmed missing/wrong key, ``2`` when the environment cannot establish
        readiness. No exception details or sensitive values are printed.
    """
    if not config.is_production():
        print("UNVERIFIED: production mode is not enabled here")
        return 2
    if not config.phi_encryption_key():
        print("NOT_READY: PHI key is absent here")
        return 1
    try:
        url = _database_url()
        if url is None:
            print("UNVERIFIED: no explicit ORM database is configured here")
            return 2
        if url.get_backend_name() != "sqlite":
            print("UNVERIFIED: this database dialect has no qualified read-only probe")
            return 2
        sample = _sealed_sample(url)
        if sample is None:
            print("UNVERIFIED: no sealed row is available for a read-only check")
            return 2
        unseal(sample)
    except Exception:
        # Driver, URL and decryption errors can include connection details or data.
        print("NOT_READY: sealed-row decrypt could not be verified here")
        return 1
    print("READY_HERE: one existing sealed row decrypted; no data was changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
