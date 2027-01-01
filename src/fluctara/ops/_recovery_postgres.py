# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — PostgreSQL client settings for portable recovery
"""Use the same named PostgreSQL database for native tools and the isolated checks."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import URL, create_engine, make_url, text
from sqlalchemy.exc import SQLAlchemyError


class PostgresRecoveryError(RuntimeError):
    """The PostgreSQL source or restore target is unsuitable for this drill."""


def _libpq_environment(url: URL) -> dict[str, str]:
    """Map explicit connection options through libpq without inheriting ambient defaults."""
    from psycopg.pq import Conninfo

    if not url.database or not (url.host or url.query.get("host")):
        raise PostgresRecoveryError("PostgreSQL recovery requires an explicit host and database")
    values = url.translate_connect_args(username="user", database="dbname")
    for key, value in url.query.items():
        if key in values or not isinstance(value, str) or key == "service":
            raise PostgresRecoveryError("ambiguous PostgreSQL recovery option")
        values[key] = value
    names = {
        item.keyword.decode(): item.envvar.decode() for item in Conninfo.parse(b"") if item.envvar
    }
    if values.keys() - names.keys():
        raise PostgresRecoveryError("unsupported PostgreSQL recovery option")
    if any("," in str(values.get(key, "")) for key in ("host", "hostaddr", "port")):
        raise PostgresRecoveryError("PostgreSQL recovery requires a single endpoint")
    # The in-process checks and the native clients must select the same server.
    if not os.environ.keys().isdisjoint(names.values()):
        raise PostgresRecoveryError("clear libpq connection defaults before recovery")
    return {"PATH": os.defpath, **{names[k]: str(v) for k, v in values.items()}}


def _require_empty_target(url: URL) -> None:
    """Refuse a database that already holds application relations, including unrelated ones."""
    occupied = text(
        """
        SELECT EXISTS (
            SELECT 1 FROM pg_catalog.pg_class AS c
            JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname <> 'information_schema' AND left(n.nspname, 3) <> 'pg_'
        )
        """
    )
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            if connection.scalar(occupied) is not False:
                raise PostgresRecoveryError("PostgreSQL recovery target is not empty")
    finally:
        engine.dispose()


def client_settings(
    reference: str,
    executable: str,
    *,
    restoring: bool,
    error_type: type[RuntimeError],
) -> tuple[dict[str, str], str]:
    """Prepare connection settings for one custom archive operation.

    Parameters
    ----------
    reference : str
        Private PostgreSQL URL or the opaque reference for a custom provider.
    executable : str
        Client selected by the authenticated plan.
    restoring : bool
        Require an empty target before running the restore client.
    error_type : type[RuntimeError]
        Public exception for the operation that requested the client settings.

    Returns
    -------
    tuple[dict[str, str], str]
        Isolated process environment and the matching private SQLAlchemy URL.

    Raises
    ------
    error_type
        The requested exception if the connection or target cannot be used safely.
    """
    if not reference.startswith(("postgresql://", "postgresql+psycopg://")):
        if Path(executable).stem in {"pg_dump", "pg_restore"}:
            raise error_type("expected a PostgreSQL recovery URL")
        # Explicit provider adapters can use opaque references instead of libpq URLs.
        return {"PATH": os.defpath, "PGDATABASE": reference}, reference
    try:
        url = make_url(reference).set(drivername="postgresql+psycopg")
        environment = _libpq_environment(url)
        if restoring:
            _require_empty_target(url)
        return environment, url.render_as_string(hide_password=False)
    except PostgresRecoveryError as exc:
        raise error_type(str(exc)) from exc
    except ImportError, ValueError, SQLAlchemyError:
        raise error_type("PostgreSQL recovery connection unavailable") from None
