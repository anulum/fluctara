# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Engine
"""SQLAlchemy engine and session factory.

Pooled file and network databases default to ``DEFAULT_DB_POOL_SIZE`` (20) plus
``DEFAULT_DB_MAX_OVERFLOW`` (25) connections — 45 in total, matching or exceeding
FastAPI's default 40-thread anyio worker limiter so concurrent synchronous
handlers do not starve one another for pool slots. Operators can override those
bounds with ``FLUCTARA_DB_POOL_SIZE``, ``FLUCTARA_DB_MAX_OVERFLOW`` and
``FLUCTARA_DB_POOL_TIMEOUT_S``.
"""

from __future__ import annotations

import math
import os
import threading
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import Engine, MetaData, create_engine, event, inspect
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool, SingletonThreadPool

from fluctara.db._schema_lock import lock_schema

#: Persistent connection pool size for pooled engines (file SQLite / PostgreSQL).
DEFAULT_DB_POOL_SIZE: int = 20

#: Maximum burst connections above :data:`DEFAULT_DB_POOL_SIZE` (20 + 25 = 45 >= 40 anyio threads).
DEFAULT_DB_MAX_OVERFLOW: int = 25

#: Seconds a pool checkout waits before failing fast instead of stalling a request.
DEFAULT_DB_POOL_TIMEOUT_S: float = 10.0

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None
#: Engines whose registered ORM tables have been created. Weak references, so a
#: collected engine cannot leave its id for a later empty engine to inherit.
_schema_ready: weakref.WeakSet[Engine] = weakref.WeakSet()
#: Re-entrant for the model import, exclusive across threads.
_schema_lock = threading.RLock()


def _pool_int_env(name: str, default: int, *, minimum: int) -> int:
    """Parse a bounded integer pool setting from the environment."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer >= {minimum}, got {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}, got {raw!r}")
    return value


def _pool_float_env(name: str, default: float) -> float:
    """Parse a positive finite float timeout setting from the environment."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive finite number, got {raw!r}") from exc
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"{name} must be a positive finite number, got {raw!r}")
    return value


def _default_db_url() -> str:
    """Resolve the ORM database URL for implicit engine initialisation.

    A hardened production service cannot write next to its working directory
    (``ProtectSystem=strict``), so the relative dev default must be
    overridable from the environment: ``FLUCTARA_DB_URL`` carries a full
    SQLAlchemy URL (the same override the alembic migrations honour) and
    ``FLUCTARA_ORM_DB_PATH`` a plain file path, consistent with the sibling
    ``FLUCTARA_*_DB_PATH`` variables.
    """
    url = os.environ.get("FLUCTARA_DB_URL")
    if url:
        return url
    path = os.environ.get("FLUCTARA_ORM_DB_PATH")
    if path:
        return sqlite_url_for_path(path)
    return "sqlite:///fluctara.db"


def sqlite_url_for_path(path: str | os.PathLike[str]) -> str:
    """Return a SQLite URL that opens exactly the file at ``path``.

    Formatting ``f"sqlite:///{path}"`` lets a ``?`` or ``#`` in the path start the
    URL's query or fragment, so SQLite would open a truncated path, a different
    file. The URL is built with :meth:`sqlalchemy.engine.URL.create`. When
    SQLAlchemy cannot render that path back unchanged, the path goes in as a
    SQLite file URI with ``uri=true``, which SQLite percent-decodes.

    Parameters
    ----------
    path : str | os.PathLike[str]
        Database file, absolute or relative to the working directory.

    Returns
    -------
    str
        SQLAlchemy URL whose database is ``path``. An ordinary path renders as
        ``sqlite:///<path>``.
    """
    database = Path(path)
    url = URL.create("sqlite", database=database.as_posix())
    rendered = url.render_as_string()
    if make_url(rendered).database == url.database:
        return rendered
    return url.set(database=database.absolute().as_uri(), query={"uri": "true"}).render_as_string()


def default_database_url() -> str:
    """Return the ORM database URL the service uses when none is given.

    Operator commands that work on the service's database resolve it the same way,
    from ``FLUCTARA_DB_URL`` or ``FLUCTARA_ORM_DB_PATH``.

    Returns
    -------
    str
        A SQLAlchemy URL.
    """
    return _default_db_url()


def _classify_sqlite_memory_url(parsed: URL) -> tuple[bool, bool]:
    """Return ``(is_memory_sqlite, is_named_uri_memory)`` for a SQLAlchemy URL.

    Plain ``sqlite:///:memory:`` (or empty database) returns ``(True, False)``.
    Named SQLite URI memory URLs return ``(True, True)`` only when URI parsing is
    actually enabled for SQLAlchemy's SQLite driver (``uri=true`` / ``1`` / ``yes`` / ``on``).
    When ``uri`` is omitted or false — even if the path starts with ``file:`` and carries
    ``?mode=memory`` — SQLAlchemy opens a literal file on disk, so this returns
    ``(False, False)`` to preserve ``QueuePool`` sizing and ``WAL`` journal mode.
    """
    if parsed.get_backend_name() != "sqlite":
        return (False, False)
    if parsed.database in (None, "", ":memory:"):
        return (True, False)
    raw_uri = parsed.query.get("uri")
    uri_first = raw_uri[0] if isinstance(raw_uri, (list, tuple)) else raw_uri
    uri_enabled = (
        str(uri_first).lower() in ("true", "1", "yes", "on") if uri_first is not None else False
    )
    if not uri_enabled:
        return (False, False)
    raw_mode = parsed.query.get("mode")
    mode_values = (
        list(raw_mode)
        if isinstance(raw_mode, (list, tuple))
        else ([raw_mode] if raw_mode is not None else [])
    )
    if any(str(v).lower() == "memory" for v in mode_values):
        return (True, True)
    if isinstance(parsed.database, str) and parsed.database.startswith("file:"):
        db_query = parse_qs(urlsplit(parsed.database).query)
        if any(v.lower() == "memory" for v in db_query.get("mode", [])):
            return (True, True)
    return (False, False)


def _engine_options(is_sqlite: bool, is_memory_sqlite: bool, uri_memory: bool) -> dict[str, Any]:
    """Return the driver and pool options for one classified database URL.

    Parameters
    ----------
    is_sqlite : bool
        The URL selects the SQLite backend.
    is_memory_sqlite : bool
        The URL names a private or shared in-memory SQLite database.
    uri_memory : bool
        The in-memory database is shared through a SQLite URI.

    Returns
    -------
    dict[str, Any]
        Keyword arguments for ``create_engine``. File and server databases get
        a bounded pool sized from the environment; in-memory SQLite keeps the
        driver's own pool, or a per-thread singleton for a shared URI.
    """
    options: dict[str, Any] = {
        "connect_args": {"check_same_thread": False} if is_sqlite else {},
        "echo": False,
    }
    if uri_memory:
        options["poolclass"] = SingletonThreadPool
    if is_memory_sqlite:
        return options
    if is_sqlite:
        options["poolclass"] = QueuePool
    options["pool_size"] = _pool_int_env("FLUCTARA_DB_POOL_SIZE", DEFAULT_DB_POOL_SIZE, minimum=1)
    options["max_overflow"] = _pool_int_env(
        "FLUCTARA_DB_MAX_OVERFLOW", DEFAULT_DB_MAX_OVERFLOW, minimum=0
    )
    options["pool_timeout"] = _pool_float_env(
        "FLUCTARA_DB_POOL_TIMEOUT_S", DEFAULT_DB_POOL_TIMEOUT_S
    )
    return options


def _install_sqlite_pragmas(engine: Engine, *, use_wal: bool) -> None:
    """Set the SQLite pragmas on every new driver connection of ``engine``.

    WAL keeps readers from blocking the single writer; busy_timeout makes a
    writer wait rather than fail with SQLITE_BUSY when another connection holds
    the write lock. Concurrent mutations on different entities run on separate
    connections, so without it they would error under load. WAL is a no-op for
    an in-memory database, so it is only requested for files.

    Parameters
    ----------
    engine : Engine
        SQLite engine whose connections receive the pragmas.
    use_wal : bool
        Request the write-ahead log journal; true only for file databases.
    """

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn: Any, _connection_record: Any) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        if use_wal:
            cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


def _create_schema(engine: Engine, metadata: MetaData) -> None:
    """Bootstrap unversioned stores and leave versioned tables to Alembic.

    Inspect a ready database without taking a writer lock. For an incomplete
    database, recheck under the lock in case another process just migrated it.
    """
    with engine.connect() as connection:
        if metadata.tables.keys() <= set(inspect(connection).get_table_names()):
            return
        if engine.dialect.name == "sqlite":
            driver = connection.connection.dbapi_connection
            if not getattr(driver, "in_transaction", False):
                connection.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            lock_schema(connection, session=False)

        tables = set(inspect(connection).get_table_names())
        if "alembic_version" in tables and not metadata.tables.keys() <= tables:
            raise RuntimeError("Incomplete versioned database. Run alembic upgrade head first.")
        metadata.create_all(bind=connection)
        connection.commit()


def init_db(db_url: str | None = None) -> None:
    """Initialise the process-wide SQLAlchemy engine and session factory.

    Parameters
    ----------
    db_url : str | None
        Explicit SQLAlchemy URL. When omitted, resolves from
        ``FLUCTARA_DB_URL``, ``FLUCTARA_ORM_DB_PATH``, or the relative
        development default ``sqlite:///fluctara.db``.
        Optional.

    Raises
    ------
    BaseException
        Any failure while creating the schema, re-raised after the new
        engine is disposed; the previously active engine stays in place.
    """
    global _engine, _SessionLocal
    if db_url is None:
        db_url = _default_db_url()
    parsed = make_url(db_url)
    is_sqlite = parsed.get_backend_name() == "sqlite"
    is_memory_sqlite, uri_memory = _classify_sqlite_memory_url(parsed)

    candidate = create_engine(db_url, **_engine_options(is_sqlite, is_memory_sqlite, uri_memory))
    if is_sqlite:
        _install_sqlite_pragmas(candidate, use_wal=not is_memory_sqlite)

    from fluctara.db.models import Base

    try:
        _create_schema(candidate, Base.metadata)
    except BaseException:
        candidate.dispose()
        raise
    with _schema_lock:
        _SessionLocal = sessionmaker(bind=candidate, autoflush=False, expire_on_commit=False)
        _engine = candidate
        if "generic_store" in Base.metadata.tables:
            _schema_ready.add(candidate)


def ensure_schema() -> None:
    """Create any registered table the current engine does not have yet.

    ``init_db`` creates the schema once, for the models imported at that moment.
    A test or a worker can then bind another engine, or import a model only when
    its route is first used. Those tables would otherwise be missing, and the
    coverage shard's later ``create_app`` call fails with ``no such table``.
    Creating the registered schema again is idempotent. A call that lands while
    the model package is still importing does not record the engine as ready.
    The lock is re-entrant for that import and exclusive across threads. Readiness
    is remembered on the engine object, not on ``id(engine)``, which CPython may
    reuse after the engine is collected.
    """
    engine = _engine
    if engine is None or engine in _schema_ready:
        return
    with _schema_lock:
        engine = _engine
        if engine is None or engine in _schema_ready:
            return
        from fluctara.db.models import Base

        if "generic_store" not in Base.metadata.tables:
            return
        _create_schema(engine, Base.metadata)
        _schema_ready.add(engine)


def get_session() -> Session:
    """Return a new SQLAlchemy ORM session, initialising the engine on first use."""
    with _schema_lock:
        if _SessionLocal is None:
            init_db()
        ensure_schema()
        assert _SessionLocal is not None
        return _SessionLocal()


def get_engine() -> Engine:
    """Return the process-wide SQLAlchemy engine, initialising it on first use."""
    with _schema_lock:
        if _engine is None:
            init_db()
        assert _engine is not None
        return _engine


def service_engine_cleanup() -> Callable[[], None]:
    """Keep a caller-supplied engine alive and release a pool opened by the service."""
    borrowed = _engine is not None

    def release() -> None:
        """Retire the session factory with its engine before the next startup."""
        global _engine, _SessionLocal
        with _schema_lock:
            if not borrowed and _engine is not None:
                pool_owner, _engine, _SessionLocal = _engine, None, None
                _schema_ready.discard(pool_owner)
                pool_owner.dispose()

    return release
