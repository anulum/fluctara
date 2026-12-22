# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test DB Engine SQLite Pragmas
"""Tests that the SQLite engine applies the concurrency-safety pragmas.

The persistent stores serialise same-entity writes in process, but writes to
different entities still hit the file from separate connections; ``busy_timeout``
turns the resulting lock contention into a short wait instead of a SQLITE_BUSY
error, and WAL lets reads proceed alongside the writer. These tests assert both
pragmas are set for a file database and that WAL is correctly skipped (a no-op)
for an in-memory one, while restoring the module globals so other tests keep the
default engine.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from fluctara.db import engine as engine_mod
from tests.conftest import _sqlite_database_url
from tests.sqlite_connection_observer import assert_failed_engine_disposed

#: The process engine and session factory when this module's first test starts.
#: Captured by ``_module_start_engine``, not at import: pytest imports every module
#: during collection, before any test runs, so an import-time capture would record
#: ``None`` even when an earlier module of the same run has bound an engine.
_MODULE_START: dict[str, object] = {}


@pytest.fixture(autouse=True, scope="module")
def _module_start_engine() -> None:
    """Record the engine this module starts with, for the final restore check."""
    _MODULE_START["engine"] = engine_mod._engine
    _MODULE_START["factory"] = engine_mod._SessionLocal


@pytest.fixture(autouse=True)
def restore_engine() -> Iterator[None]:
    """Put back the process engine after every pragma test.

    ``init_db`` replaces the process engine. Two tests dispose that replacement
    and do not request a fixture, so the next module inherited a disposed
    in-memory engine that ``ensure_schema`` still treated as ready. The
    presentation-lens route then failed with ``no such table: generic_store``.
    """
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    saved_ready = set(engine_mod._schema_ready)
    try:
        yield
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        engine_mod._schema_ready.clear()
        engine_mod._schema_ready.update(saved_ready)


def test_schema_failure_is_atomic_and_does_not_replace_the_active_engine(tmp_path: Path) -> None:
    """An index name collision must not strand tables without their indexes."""
    engine_mod.init_db("sqlite:///:memory:")
    prior = engine_mod.get_engine()
    url = _sqlite_database_url(tmp_path / "first-open.db")
    observer = create_engine(url)
    try:
        with observer.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE unrelated (id INTEGER)")
            conn.exec_driver_sql("CREATE INDEX ix_gs_user ON unrelated(id)")
        with (
            assert_failed_engine_disposed(observer),
            pytest.raises(sqlalchemy.exc.OperationalError, match="ix_gs_user"),
        ):
            engine_mod.init_db(url)
        with observer.begin() as conn:
            tables = conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'")
            assert list(tables.scalars()) == ["unrelated"]
            conn.exec_driver_sql("DROP INDEX ix_gs_user")
        assert engine_mod.get_engine() is prior
        with engine_mod.get_session() as session:
            assert session.get_bind() is prior
        engine_mod.init_db(url)
        with observer.connect() as conn:
            assert (
                conn.exec_driver_sql(
                    "SELECT tbl_name FROM sqlite_master WHERE name='ix_gs_user'"
                ).scalar_one()
                == "generic_store"
            )
    finally:
        observer.dispose()
        engine_mod.get_engine().dispose()
        prior.dispose()


def test_existing_schema_opens_while_another_connection_is_writing(tmp_path: Path) -> None:
    """Reopening an initialized WAL database must not contend for a writer slot."""
    url = _sqlite_database_url(tmp_path / "reopen.db")
    engine_mod.init_db(url)
    first = engine_mod.get_engine()
    try:
        with first.connect() as writer:
            writer.exec_driver_sql("BEGIN IMMEDIATE")
            engine_mod.init_db(url)
            with engine_mod.get_session() as session:
                assert session.execute(text("SELECT count(*) FROM generic_store")).scalar_one() == 0
    finally:
        engine_mod.get_engine().dispose()
        first.dispose()


def _pragma(session: Session, name: str) -> object:
    """Return the scalar value of SQLite ``PRAGMA <name>`` on ``session``."""
    return session.execute(text(f"PRAGMA {name}")).scalar()


@pytest.fixture
def delimited_directory(tmp_path: Path) -> Path:
    """Return a directory whose name carries URL delimiters.

    A ``?`` or ``#`` in a path that is formatted into ``sqlite:///…`` starts the
    URL's query or fragment, so SQLite opens a truncated path. Windows paths cannot
    hold ``?``.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable parent directory.

    Returns
    -------
    pathlib.Path
        The created directory.
    """
    name = "url delimiters %3F#"
    if os.name != "nt":
        name += "?"
    directory = tmp_path / name
    directory.mkdir()
    return directory


def _opened_file(engine: Any) -> Path:
    """Return the file the engine's ``main`` database is attached from.

    Parameters
    ----------
    engine : sqlalchemy.Engine
        Engine to connect through.

    Returns
    -------
    pathlib.Path
        Path SQLite reports for the ``main`` schema.
    """
    with engine.connect() as connection:
        attached: object = connection.exec_driver_sql(
            "SELECT file FROM pragma_database_list WHERE name = 'main'"
        ).scalar_one()
    assert isinstance(attached, str)
    return Path(attached)


def test_file_engine_enables_wal_fk_and_busy_timeout(tmp_path: Path, restore_engine: None) -> None:
    """File-backed SQLite engines enable foreign keys, busy timeout, and WAL."""
    engine_mod.init_db(_sqlite_database_url(tmp_path / "fluctara.db"))
    session = engine_mod.get_session()
    try:
        assert _pragma(session, "foreign_keys") == 1
        assert _pragma(session, "busy_timeout") == 5000
        assert str(_pragma(session, "journal_mode")).lower() == "wal"
    finally:
        session.close()


def test_memory_engine_sets_busy_timeout_and_skips_wal(restore_engine: None) -> None:
    """In-memory SQLite engines set foreign keys and busy timeout while keeping memory journal."""
    engine_mod.init_db("sqlite:///:memory:")
    session = engine_mod.get_session()
    try:
        assert _pragma(session, "foreign_keys") == 1
        assert _pragma(session, "busy_timeout") == 5000
        # WAL is meaningless in memory; the journal stays the in-memory mode.
        assert str(_pragma(session, "journal_mode")).lower() == "memory"
    finally:
        session.close()


def test_pytest_database_url_keeps_literal_delimiters(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Open the test database at its literal path through the real SQLite engine.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Disposable parent directory.
    restore_engine : None
        Fixture that restores the original engine and session factory.
    monkeypatch : pytest.MonkeyPatch
        Fixture that restores the database URL after the test.
    """
    directory_name = "database space %3F#"
    if os.name != "nt":
        directory_name += "?"
    directory = tmp_path / directory_name
    directory.mkdir()
    database = directory / "fluctara.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", _sqlite_database_url(database))

    engine_mod.init_db()
    engine = engine_mod.get_engine()
    try:
        with engine.connect() as connection:
            attached_file: object = connection.exec_driver_sql(
                "SELECT file FROM pragma_database_list WHERE name = 'main'"
            ).scalar_one()
            assert isinstance(attached_file, str)
            assert Path(attached_file).samefile(database)
        assert database.is_file()
    finally:
        engine.dispose()


def test_init_db_resolves_full_url_from_environment(
    delimited_directory: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``FLUCTARA_DB_URL`` takes precedence over ``FLUCTARA_ORM_DB_PATH``."""
    # FLUCTARA_DB_URL carries a complete SQLAlchemy URL and wins over the
    # path-only variable — a hardened service points the ORM store away from
    # its read-only working directory this way.
    target = delimited_directory / "orm-url.db"
    ignored = delimited_directory / "ignored.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", _sqlite_database_url(target))
    monkeypatch.setenv("FLUCTARA_ORM_DB_PATH", str(ignored))
    engine_mod.init_db()
    assert engine_mod._engine is not None
    try:
        assert _opened_file(engine_mod._engine).samefile(target)
    finally:
        engine_mod._engine.dispose()
    assert not ignored.exists()


def test_init_db_resolves_path_from_environment(
    delimited_directory: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``FLUCTARA_ORM_DB_PATH`` supplies the SQLite file when ``FLUCTARA_DB_URL`` is unset.

    The path keeps its URL delimiters: the service opens that exact file, not a
    truncated path.
    """
    target = delimited_directory / "orm-path.db"
    monkeypatch.delenv("FLUCTARA_DB_URL", raising=False)
    monkeypatch.setenv("FLUCTARA_ORM_DB_PATH", str(target))
    engine_mod.init_db()
    assert engine_mod._engine is not None
    try:
        assert _opened_file(engine_mod._engine).samefile(target)
    finally:
        engine_mod._engine.dispose()


def test_init_db_explicit_url_beats_environment(
    delimited_directory: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit ``init_db(url)`` argument overrides environment variables."""
    explicit = delimited_directory / "explicit.db"
    from_environment = delimited_directory / "env.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", _sqlite_database_url(from_environment))
    engine_mod.init_db(_sqlite_database_url(explicit))
    assert engine_mod._engine is not None
    try:
        assert _opened_file(engine_mod._engine).samefile(explicit)
    finally:
        engine_mod._engine.dispose()
    assert not from_environment.exists()


def test_init_db_falls_back_to_relative_dev_default(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When no URL or path override is configured, ``init_db`` uses ``sqlite:///fluctara.db``."""
    monkeypatch.delenv("FLUCTARA_DB_URL", raising=False)
    monkeypatch.delenv("FLUCTARA_ORM_DB_PATH", raising=False)
    monkeypatch.chdir(tmp_path)  # keep the created dev file out of the repo
    engine_mod.init_db()
    assert engine_mod._engine is not None
    assert engine_mod._engine.url.database == "fluctara.db"


def test_file_engine_default_pool_exceeds_anyio_worker_limit(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """File-backed engines default to 45 total pooled connections (>= 40 anyio threads)."""
    from sqlalchemy.pool import QueuePool

    monkeypatch.delenv("FLUCTARA_DB_POOL_SIZE", raising=False)
    monkeypatch.delenv("FLUCTARA_DB_MAX_OVERFLOW", raising=False)
    monkeypatch.delenv("FLUCTARA_DB_POOL_TIMEOUT_S", raising=False)
    engine_mod.init_db(_sqlite_database_url(tmp_path / "pooled.db"))
    engine = engine_mod.get_engine()
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == engine_mod.DEFAULT_DB_POOL_SIZE == 20
        assert engine.pool._max_overflow == engine_mod.DEFAULT_DB_MAX_OVERFLOW == 25
        assert engine.pool.size() + engine.pool._max_overflow >= 40
        assert engine.pool._timeout == engine_mod.DEFAULT_DB_POOL_TIMEOUT_S == 10.0
    finally:
        engine.dispose()


def test_file_engine_honours_pool_environment_overrides(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Operators can tune pool size, overflow, and timeout through environment variables."""
    from sqlalchemy.pool import QueuePool

    monkeypatch.setenv("FLUCTARA_DB_POOL_SIZE", "8")
    monkeypatch.setenv("FLUCTARA_DB_MAX_OVERFLOW", "4")
    monkeypatch.setenv("FLUCTARA_DB_POOL_TIMEOUT_S", "3.5")
    engine_mod.init_db(_sqlite_database_url(tmp_path / "custom_pool.db"))
    engine = engine_mod.get_engine()
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 8
        assert engine.pool._max_overflow == 4
        assert engine.pool._timeout == 3.5
    finally:
        engine.dispose()

    captured: dict[str, object] = {}
    real_create_engine = create_engine

    def _capture_pg_engine(url: str, **kwargs: object) -> Any:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return real_create_engine("sqlite:///:memory:")

    with monkeypatch.context() as patch:
        patch.setattr(engine_mod, "create_engine", _capture_pg_engine)
        engine_mod.init_db("postgresql+psycopg://localhost:5432/fluctara")
        pg_engine = engine_mod.get_engine()
        try:
            assert captured["url"] == "postgresql+psycopg://localhost:5432/fluctara"
            pg_kwargs = captured["kwargs"]
            assert isinstance(pg_kwargs, dict)
            assert pg_kwargs["connect_args"] == {}
            assert "poolclass" not in pg_kwargs
            assert pg_kwargs["pool_size"] == 8
            assert pg_kwargs["max_overflow"] == 4
            assert pg_kwargs["pool_timeout"] == 3.5
        finally:
            pg_engine.dispose()


@pytest.mark.parametrize(
    ("env_var", "bad_value"),
    [
        ("FLUCTARA_DB_POOL_SIZE", "0"),
        ("FLUCTARA_DB_POOL_SIZE", "not-an-int"),
        ("FLUCTARA_DB_MAX_OVERFLOW", "-1"),
        ("FLUCTARA_DB_MAX_OVERFLOW", "bad"),
        ("FLUCTARA_DB_POOL_TIMEOUT_S", "0"),
        ("FLUCTARA_DB_POOL_TIMEOUT_S", "-2.5"),
        ("FLUCTARA_DB_POOL_TIMEOUT_S", "nan"),
        ("FLUCTARA_DB_POOL_TIMEOUT_S", "inf"),
        ("FLUCTARA_DB_POOL_TIMEOUT_S", "nope"),
    ],
)
def test_file_engine_rejects_invalid_pool_environment_values(
    tmp_path: Path,
    restore_engine: None,
    monkeypatch: pytest.MonkeyPatch,
    env_var: str,
    bad_value: str,
) -> None:
    """Invalid pool sizing environment variables fail closed with ValueError."""
    monkeypatch.setenv(env_var, bad_value)
    with pytest.raises(ValueError, match=env_var):
        engine_mod.init_db(_sqlite_database_url(tmp_path / "bad_pool.db"))


def test_default_database_url_and_lazy_init_helpers(
    delimited_directory: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``default_database_url``, ``get_session``, and ``get_engine`` lazily initialise cleanly."""
    target = delimited_directory / "lazy.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", _sqlite_database_url(target))
    assert engine_mod.default_database_url() == _sqlite_database_url(target)

    engine_mod._engine = None
    engine_mod._SessionLocal = None
    session = engine_mod.get_session()
    try:
        assert session.execute(text("SELECT 1")).scalar() == 1
    finally:
        session.close()
        if engine_mod._engine is not None:
            engine_mod._engine.dispose()

    engine_mod._engine = None
    engine_mod._SessionLocal = None
    eng = engine_mod.get_engine()
    try:
        assert _opened_file(eng).samefile(target)
    finally:
        eng.dispose()

    import fluctara.db.models as models_mod

    class _EmptyBase(DeclarativeBase):
        pass

    with monkeypatch.context() as patch:
        patch.setattr(models_mod, "Base", _EmptyBase)
        engine_mod.init_db("sqlite:///:memory:")
        partial_eng = engine_mod.get_engine()
        assert partial_eng not in engine_mod._schema_ready
        engine_mod.ensure_schema()
        assert partial_eng not in engine_mod._schema_ready

    real_lock = engine_mod._schema_lock
    waiting_for_lock = threading.Event()

    class _SignallingLock:
        def __enter__(self) -> object:
            waiting_for_lock.set()
            return real_lock.__enter__()

        def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
            return real_lock.__exit__(exc_type, exc, tb)

    real_lock.acquire()
    worker: threading.Thread | None = None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(engine_mod, "_schema_lock", _SignallingLock())
            worker = threading.Thread(target=engine_mod.ensure_schema)
            worker.start()
            assert waiting_for_lock.wait(timeout=5.0)
            engine_mod.ensure_schema()
            assert partial_eng in engine_mod._schema_ready
    finally:
        real_lock.release()
        if worker is not None:
            worker.join(timeout=5.0)
    try:
        with partial_eng.connect() as conn:
            table = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='generic_store'")
            ).scalar()
            assert table == "generic_store"
    finally:
        partial_eng.dispose()


def test_init_db_supports_sqlite_uri_mode_memory_without_queuepool_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """file:...?mode=memory URIs use SingletonThreadPool without QueuePool kwargs."""
    from sqlalchemy import text

    from fluctara.db import engine as engine_mod

    monkeypatch.setenv("FLUCTARA_DB_POOL_SIZE", "4")
    monkeypatch.setenv("FLUCTARA_DB_MAX_OVERFLOW", "2")
    monkeypatch.setenv("FLUCTARA_DB_POOL_TIMEOUT_S", "3.0")

    engine_mod.init_db("sqlite:///file:pm_health_uri_mem?mode=memory&cache=shared&uri=true")
    with engine_mod.get_engine().connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar_one() == 1


def test_plain_memory_sqlite_uses_singleton_thread_pool(restore_engine: None) -> None:
    """Plain ``sqlite:///:memory:`` uses ``SingletonThreadPool`` without WAL."""
    from sqlalchemy.pool import SingletonThreadPool

    engine_mod.init_db("sqlite:///:memory:")
    engine = engine_mod.get_engine()
    assert isinstance(engine.pool, SingletonThreadPool)
    session = engine_mod.get_session()
    try:
        assert session.execute(text("SELECT 1")).scalar() == 1
        assert str(_pragma(session, "journal_mode")).lower() == "memory"
    finally:
        session.close()


def test_file_named_with_mode_memory_substring_keeps_queue_pool_and_wal(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An ordinary SQLite filename containing ``mode=memory`` keeps QueuePool and WAL."""
    from sqlalchemy.pool import QueuePool

    monkeypatch.setenv("FLUCTARA_DB_POOL_SIZE", "7")
    monkeypatch.setenv("FLUCTARA_DB_MAX_OVERFLOW", "3")
    monkeypatch.setenv("FLUCTARA_DB_POOL_TIMEOUT_S", "4.5")
    tricky = tmp_path / "file-mode=memory-test.db"
    engine_mod.init_db(_sqlite_database_url(tricky))
    engine = engine_mod.get_engine()
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 7
    assert engine.pool._max_overflow == 3
    assert engine.pool._timeout == pytest.approx(4.5)
    session = engine_mod.get_session()
    try:
        assert str(_pragma(session, "journal_mode")).lower() == "wal"
    finally:
        session.close()


def test_file_prefixed_mode_memory_without_uri_enabled_keeps_file_pool_and_wal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restore_engine: None
) -> None:
    """SQLite opens literal files unless URI handling is explicitly enabled."""
    from sqlalchemy import text
    from sqlalchemy.pool import QueuePool, SingletonThreadPool

    from fluctara.db import engine as db_engine

    monkeypatch.chdir(tmp_path)
    for url, expected_file in (
        ("sqlite:///file:literal.db?mode=memory", "file:literal.db"),
        ("sqlite:///file:literal-false.db?mode=memory&uri=false", "file:literal-false.db"),
    ):
        # From SQLAlchemy 2.1 the driver also diagnoses the deliberately ignored mode.
        with (
            nullcontext()
            if sqlalchemy.__version__.startswith("2.0.")
            else pytest.warns(SAWarning, match="'mode'.*ignored.*uri=true")
        ):
            db_engine.init_db(url)
        eng = db_engine.get_engine()
        try:
            assert isinstance(eng.pool, QueuePool)
            with eng.connect() as conn:
                mode: object = conn.execute(text("PRAGMA journal_mode")).scalar_one()
                assert str(mode).lower() == "wal"
            assert (tmp_path / expected_file).exists()
        finally:
            eng.dispose()

    # Positive control: uri=true opens a genuine shared in-memory DB without creating a file.
    db_engine.init_db("sqlite:///file:real_memory?mode=memory&cache=shared&uri=true")
    mem_eng = db_engine.get_engine()
    try:
        assert isinstance(mem_eng.pool, SingletonThreadPool)
        with mem_eng.connect() as conn:
            mem_mode: object = conn.execute(text("PRAGMA journal_mode")).scalar_one()
            assert str(mem_mode).lower() == "memory"
        assert not (tmp_path / "file:real_memory").exists()
    finally:
        mem_eng.dispose()

    assert db_engine._classify_sqlite_memory_url(
        make_url("postgresql+psycopg://localhost:5432/fluctara")
    ) == (False, False)
    assert db_engine._classify_sqlite_memory_url(make_url("sqlite:///plain.db?uri=true")) == (
        False,
        False,
    )
    assert db_engine._classify_sqlite_memory_url(
        make_url("sqlite:///file:disk.db?mode=rwc&uri=true")
    ) == (False, False)
    assert db_engine._classify_sqlite_memory_url(
        URL.create("sqlite", database="file:embedded?mode=memory", query={"uri": "true"})
    ) == (True, True)


def test_sqlite_url_for_an_ordinary_path_is_the_plain_form() -> None:
    """A path without URL delimiters renders exactly as ``sqlite:///<path>``."""
    assert (
        engine_mod.sqlite_url_for_path("/var/lib/fluctara/app.sqlite3")
        == "sqlite:////var/lib/fluctara/app.sqlite3"
    )
    assert engine_mod.sqlite_url_for_path(Path("fluctara.db")) == "sqlite:///fluctara.db"


def test_sqlite_url_for_a_delimited_path_opens_that_file(delimited_directory: Path) -> None:
    """A path with ``?``, ``#`` and an escaped delimiter opens the named file and no other.

    Parameters
    ----------
    delimited_directory : pathlib.Path
        Directory whose name carries URL delimiters.
    """
    target = delimited_directory / "named.db"
    engine = create_engine(engine_mod.sqlite_url_for_path(target))
    try:
        assert _opened_file(engine).samefile(target)
    finally:
        engine.dispose()
    assert sorted(path.name for path in delimited_directory.iterdir()) == ["named.db"]


def test_sqlite_url_falls_back_to_a_file_uri_when_the_rendered_path_changes(
    delimited_directory: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When SQLAlchemy cannot render the path back unchanged, a SQLite file URI keeps it.

    SQLAlchemy 2.0 could leave a path delimiter unescaped, and the declared
    dependency range still admits it. The stand-in parser reads the rendered URL
    back with its path cut at the delimiter, as such a release did, so the
    rendered form no longer names the file.

    Parameters
    ----------
    delimited_directory : pathlib.Path
        Directory whose name carries URL delimiters.
    monkeypatch : pytest.MonkeyPatch
        Fixture that restores the module's URL parser.
    """

    def truncating_parser(rendered: str) -> URL:
        parsed = make_url(rendered)
        return parsed.set(database=str(Path(str(parsed.database)).parent))

    target = delimited_directory / "fallback.db"
    monkeypatch.setattr(engine_mod, "make_url", truncating_parser)
    url = engine_mod.sqlite_url_for_path(target)
    monkeypatch.undo()

    parsed = make_url(url)
    assert parsed.query.get("uri") == "true"
    assert parsed.database == target.absolute().as_uri()
    engine = create_engine(url)
    try:
        assert _opened_file(engine).samefile(target)
    finally:
        engine.dispose()


def test_sqlite_url_for_a_relative_delimited_path_opens_it_below_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative path with URL delimiters opens below the working directory.

    On POSIX the ``?`` forces the file URI form, which anchors the relative path at
    the working directory. Windows paths cannot hold ``?``.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Working directory for the relative path.
    monkeypatch : pytest.MonkeyPatch
        Fixture that restores the working directory.
    """
    name = "relative %3F#" + ("?" if os.name != "nt" else "") + ".db"
    monkeypatch.chdir(tmp_path)
    engine = create_engine(engine_mod.sqlite_url_for_path(name))
    try:
        assert _opened_file(engine).samefile(tmp_path / name)
    finally:
        engine.dispose()
    assert sorted(path.name for path in tmp_path.iterdir()) == [name]


def test_pragma_module_restores_the_process_engine() -> None:
    """Later modules must see the engine this module started with.

    Run before
    ``test_evidence_contract_and_presentation_lens.py::TestPresentationLensProfilePersistence``.
    Without the restore, that class fails with ``no such table: generic_store``.
    """
    assert engine_mod._engine is _MODULE_START["engine"]
    assert engine_mod._SessionLocal is _MODULE_START["factory"]


def test_a_schema_is_created_inside_a_transaction_the_driver_already_opened(
    tmp_path: Path,
) -> None:
    """A driver that opens its transactions itself gets no second BEGIN."""
    engine = create_engine(
        _sqlite_database_url(tmp_path / "implicit.db"), connect_args={"autocommit": False}
    )
    try:
        with engine.connect() as connection:
            driver = connection.connection.dbapi_connection
            assert driver is not None and driver.in_transaction
        engine_mod._create_schema(engine, _Tables.metadata)
        with engine.connect() as connection:
            tables = connection.exec_driver_sql("SELECT name FROM sqlite_master").scalars().all()
        assert "implicit_transaction_probe" in tables
    finally:
        engine.dispose()


class _Tables(DeclarativeBase):
    """The schema of the test above."""


class _Probe(_Tables):
    """One table to create."""

    __tablename__ = "implicit_transaction_probe"
    id: Mapped[int] = mapped_column(primary_key=True)
