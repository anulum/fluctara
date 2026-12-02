# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Alembic configuration test support
"""The repository's Alembic configuration, bound to the one database a test migrates."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config

REPOSITORY = Path(__file__).resolve().parents[1]


def alembic_config(database_url: str) -> Config:
    """Return the repository's Alembic configuration for one test database.

    Every pytest session gives the application its own ``FLUCTARA_DB_URL``
    (``tests/conftest.py``), and ``migrations/env.py`` ranks that variable above
    ``sqlalchemy.url``. The explicit-URL attribute outranks both, so a migration
    test always upgrades and downgrades the database it names, never the
    session's shared one.

    The URL is not written to ``sqlalchemy.url``: that option goes through
    ``ConfigParser`` interpolation, which refuses a ``%`` such as an escaped
    path delimiter, and ``env.py`` reads it only when no attribute is given.

    Parameters
    ----------
    database_url : str
        SQLAlchemy URL of the database the test migrates.

    Returns
    -------
    alembic.config.Config
        Configuration with an absolute script location and the explicit URL.
    """
    config = Config(str(REPOSITORY / "alembic.ini"))
    config.set_main_option("script_location", str(REPOSITORY / "src/fluctara/db/migrations"))
    config.attributes["fluctara_explicit_database_url"] = database_url
    return config
