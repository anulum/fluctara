# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Fixtures
"""Shared test fixtures for Fluctara test suite."""

from __future__ import annotations

import os
import sys
import threading
import time
import weakref
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Connection, Engine
from starlette.types import ASGIApp

from tests.orm_session_support import release_test_sessions
from tests.sqlite_connection_origin import install as _record_sqlite_origins
from tests.thread_custody_support import (
    CPU_REPORT_ENV,
    append_cpu_report,
    cpu_snapshot,
    describe,
    left_running,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_PATH = PROJECT_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    # Keep tests importable even if the repo was moved after the venv was created.
    sys.path.insert(0, str(SRC_PATH))

# Every SQLite connection of the run names where it was opened, so an "unclosed database"
# report names the leaking call site rather than only the test that happened to collect it.
_SQLITE_ORIGINS = pytest.MonkeyPatch()
_record_sqlite_origins(_SQLITE_ORIGINS)

# Server import checks its authentication configuration before fixture setup.
_TEST_AUTH_ENV = pytest.MonkeyPatch()
if not os.environ.get("FLUCTARA_AUTH_SECRET"):
    _TEST_AUTH_ENV.setenv("FLUCTARA_AUTH_SECRET", token_urlsafe(32))

#: Account on the operator's Enterprise list, which the service reads once at its import.
ENTERPRISE_ACCOUNT = "test_enterprise_user"
os.environ.setdefault("FLUCTARA_ENTERPRISE_USERS", ENTERPRISE_ACCOUNT)

import fluctara.audio.synthesizer as _audio_engine  # noqa: E402
from fluctara.platform.auth import create_token, get_auth_secret  # noqa: E402
from fluctara.server import create_app  # noqa: E402

# The public site's unittest modules need the site lock and run in pages.yml, not here.
collect_ignore = ["website"]


_ENGINE_POOLS: weakref.WeakKeyDictionary[Engine, set[int]] = weakref.WeakKeyDictionary()
"""Pools already bound to their engine's lifetime, by engine."""


@event.listens_for(Engine, "engine_connect")
def _close_pooled_connections_with_their_engine(connection: Connection) -> None:
    """Dispose an engine's pool when the engine itself is garbage collected.

    A fixture or a store that drops its engine without ``dispose()`` leaves the pooled
    database connections to the collector. Python 3.13 reports each such SQLite connection
    as an unclosed database, at whatever test happens to be running when the collector
    gets to it, and the suite turns that warning into a failure of the wrong test. Tying
    the pool to the engine closes those connections at the moment the engine dies, which
    is when an explicit ``dispose()`` would have run. An engine still in use is untouched,
    and a pool the engine creates after a ``dispose()`` is bound in the same way.
    """
    engine = connection.engine
    pool = engine.pool
    bound = _ENGINE_POOLS.setdefault(engine, set())
    if id(pool) not in bound:
        bound.add(id(pool))
        weakref.finalize(engine, pool.dispose)


def _sqlite_database_url(database: Path) -> str:
    """Render a URL that preserves the full temporary database path.

    The test session renders its URLs the way the service does, through
    :func:`fluctara.db.engine.sqlite_url_for_path`.
    """
    from fluctara.db.engine import sqlite_url_for_path

    return sqlite_url_for_path(database)


def pytest_configure(config: pytest.Config) -> None:
    """Isolate application authentication and the implicit test database.

    Parameters
    ----------
    config : pytest.Config
        Pytest configuration that owns the directory and environment cleanup.
    """
    config.add_cleanup(_TEST_AUTH_ENV.undo)
    if os.environ.get("FLUCTARA_DB_URL") or os.environ.get("FLUCTARA_ORM_DB_PATH"):
        return
    directory = TemporaryDirectory(prefix="fluctara-pytest-db-")
    config.add_cleanup(directory.cleanup)
    environment = pytest.MonkeyPatch()
    config.add_cleanup(environment.undo)
    database = Path(directory.name) / "fluctara.db"
    environment.setenv("FLUCTARA_DB_URL", _sqlite_database_url(database))


def _test_token(user_id: str = "test_user") -> str:
    return create_token(user_id, get_auth_secret())


# Some legacy coverage tests swap fluctara.audio.synthesizer's module-level Rust
# generator classes with fakes and restore only _HAS_RUST — leaving the fakes in
# place leaks into later tests (e.g. the chaos routes, whose Rust path then hits a
# fake lacking generate_chaos_modulated). Snapshot the import-time hooks once and
# restore them after every test so this whole class of leak cannot occur.
_AUDIO_ENGINE_HOOKS = (
    "_HAS_RUST",
    "RustBinauralGenerator",
    "RustIsochronicGenerator",
    "RustSpatialProcessor",
    "RustNoiseGenerator",
    "RustMultiCarrierMixer",
    "RustChaosEngine",
    "RustGenerativeEngine",
)
_AUDIO_ENGINE_ORIGINALS = {
    name: getattr(_audio_engine, name)
    for name in _AUDIO_ENGINE_HOOKS
    if hasattr(_audio_engine, name)
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    # Performance budgets live in Test*Performance / *Budgets classes. They measure
    # processor time, so a busy computer does not fail them. The `perf` mark lets a
    # run select them, or leave them out because they repeat an operation many times.
    for item in items:
        cls_obj = getattr(item, "cls", None)
        cls = cls_obj.__name__ if cls_obj is not None else ""
        if cls.endswith(("Performance", "Budgets")):
            item.add_marker(pytest.mark.perf)


@pytest.fixture(scope="module", autouse=True)
def _no_project_thread_outlives_its_module(request: pytest.FixtureRequest) -> Iterator[None]:
    """Fail a module whose tests leave a thread running project code.

    A device generator or worker left running competes for the GIL with every later test;
    :mod:`tests.thread_custody_support` explains which threads count, and the per-module CPU
    report it writes when ``FLUCTARA_THREAD_CPU_REPORT`` is set.
    """
    report = os.environ.get(CPU_REPORT_ENV)
    before = set(threading.enumerate())
    started = time.monotonic()
    cpu_at_start = cpu_snapshot() if report else {}
    yield
    if report:
        append_cpu_report(
            Path(report), request.node.nodeid, cpu_at_start, time.monotonic() - started
        )
    survivors = left_running(before)
    if survivors:
        pytest.fail(
            "threads left running by this module: " + "; ".join(map(describe, survivors)),
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _release_owned_orm_sessions() -> Iterator[None]:
    """Close the ORM sessions a test opened through ``owned_session``, with their engines."""
    yield
    release_test_sessions()


@pytest.fixture(autouse=True)
def _reset_process_local_rate_limits() -> Iterator[None]:
    """Drop in-memory rate-limit observations between tests.

    The suite's session-scoped app keeps the limiter instances, and the audio
    budget is 30 requests per minute. Without this, a later probe in the same
    process receives 429 before the handler can refuse the payload. Shared
    counter rows are left in place; production limits are not raised.
    """
    from fluctara.middleware.rate_limiter import RateLimiterMiddleware

    RateLimiterMiddleware.reset_all_local_buckets()
    yield
    RateLimiterMiddleware.reset_all_local_buckets()


@pytest.fixture(autouse=True)
def _restore_audio_engine_hooks() -> Iterator[None]:
    yield
    for name, value in _AUDIO_ENGINE_ORIGINALS.items():
        if getattr(_audio_engine, name, None) is not value:
            setattr(_audio_engine, name, value)


@pytest.fixture(autouse=True)
def _restore_device_managers() -> Iterator[None]:
    """Put back the device managers of the REST and WebSocket modules after each test.

    Many tests install a manager of their own, most of them without the consent check. Left in
    place it accepts the frames of every account that a later test in the same process uses.
    """
    from fluctara.api.v1 import devices as rest_devices
    from fluctara.ws import devices as socket_devices

    managers = rest_devices._manager, socket_devices._manager
    yield
    rest_devices._manager, socket_devices._manager = managers


def make_authed_client(app: ASGIApp | None = None) -> TestClient:
    """Create a TestClient with auth headers for module-level use."""
    c = TestClient(app or create_app())
    c.headers["Authorization"] = f"Bearer {_test_token()}"
    return c


@pytest.fixture(scope="session")
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {_test_token()}"
    return c


@pytest.fixture(scope="module")
def pro_members(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Let the payment provider report a running Pro plan for every account of a test file.

    The provider is a local server and the application asks it through its real client. A
    file about a paid feature uses the fixture; the plans have tests of their own.
    """
    from tests.membership_provider import PolarState, membership_provider
    from tests.paid_membership import own_billing

    customers: defaultdict[str, PolarState] = defaultdict(lambda: PolarState(product="test-pro"))
    with (
        membership_provider(customers) as address,
        own_billing(
            tmp_path_factory.mktemp("billing"),
            POLAR_ACCESS_TOKEN="local-provider-test",
            POLAR_API_BASE=address,
            POLAR_PRODUCT_PRO_MONTHLY="test-pro",
        ),
    ):
        yield


@pytest.fixture
def grant_biometrics(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[str], None]]:
    """Record explicit choices for named test accounts in an isolated rights store."""
    from fluctara.api.v1.privacy import reset_rights_store

    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))

    def grant(user_id: str) -> None:
        """Exercise the authenticated consent route as this account."""
        reply = client.post(
            "/api/v1/privacy/consent",
            headers={"Authorization": f"Bearer {create_token(user_id, get_auth_secret())}"},
            json={"purpose": "PUR-BIOMETRIC", "granted": True},
        )
        assert reply.status_code == 200

    try:
        yield grant
    finally:
        reset_rights_store()


@pytest.fixture
def render_client(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Serve generator routes through real queued admission and sealed, isolated result custody.

    Reuse the suite's immutable API registration. Each invocation starts and stops
    the real lifespan with fresh billing storage and verifies that its queue stores
    close, so route compilation is shared while admitted work remains isolated.
    Every POST generator requires an ``Idempotency-Key``; callers pass one per distinct render.
    """
    from fluctara.api.v1 import billing
    from fluctara.billing.subscriptions import SubscriptionBilling

    monkeypatch.setenv("FLUCTARA_BILLING_DB_PATH", str(tmp_path / "billing.db"))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "synthetic-render-custody-key")
    monkeypatch.delenv("POLAR_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setattr(billing, "_engine", SubscriptionBilling())
    assert not hasattr(app.state, "resource_stores")
    with TestClient(app) as value:
        assert app.state.render_queue_lifespan is True
        value.headers["Authorization"] = f"Bearer {_test_token()}"
        yield value
    assert app.state.render_queue_lifespan is False
    assert not hasattr(app.state, "resource_stores")


@pytest.fixture
def enterprise_client(render_client: TestClient) -> TestClient:
    """Sign the render client in as the account on the operator's Enterprise list."""
    render_client.headers["Authorization"] = f"Bearer {_test_token(ENTERPRISE_ACCOUNT)}"
    return render_client
