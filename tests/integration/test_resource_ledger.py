# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resource admission database integration
"""Exercise actual independent billing connections and durable operation receipts."""

from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from multiprocessing import get_context
from pathlib import Path
from threading import Barrier

import pytest

from fluctara.billing.resource_ledger import ResourceConflict, ResourceIntent, ResourceLedger


def test_failed_schema_initialization_rolls_back_and_reopens(tmp_path: Path) -> None:
    """Late schema failure preserves existing data and releases the initialisation transaction."""
    import sqlite3

    path = str(tmp_path / "billing.db")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE existing_customer_data (value TEXT)")
        db.execute("INSERT INTO existing_customer_data VALUES ('preserve')")
        db.execute("CREATE INDEX resource_windows ON existing_customer_data(value)")
    with pytest.raises(sqlite3.OperationalError):
        ResourceLedger(path)
    with closing(sqlite3.connect(path, timeout=0)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        assert db.execute("SELECT * FROM existing_customer_data").fetchall() == [("preserve",)]
        assert (
            db.execute(
                "SELECT name FROM sqlite_master WHERE name IN "
                "('resource_operations','resource_window_usage')"
            ).fetchall()
            == []
        )
        db.execute("DROP INDEX resource_windows")
    ledger = ResourceLedger(path)
    try:
        assert ledger.reserve(intent("recovered"), now=110).status == "reserved"
    finally:
        ledger.close()


def intent(key: str) -> ResourceIntent:
    """Construct an explicit synthetic technical policy, not a subscription price."""
    return ResourceIntent(
        "owner", key, "native-render.v1", "a" * 64, "capacity.v1", "FREE", 100, 200, 1
    )


@pytest.mark.parametrize("same_intent", [False, True])
def test_last_unit_and_dispatch_are_atomic_between_connections(
    tmp_path: Path, same_intent: bool
) -> None:
    """Two connections compete for one unit; replay shares identity and only one starts."""
    path = str(tmp_path / "billing.db")
    ledgers = [ResourceLedger(path), ResourceLedger(path)]
    barrier = Barrier(2)

    def admit(index: int) -> tuple[str, str | None] | None:
        """Submit a public ledger operation after both connections reach the barrier."""
        barrier.wait(timeout=300)
        ledger = ledgers[index]
        try:
            row = ledger.reserve(intent("same" if same_intent else str(index)), now=110)
            return row.operation_id, ledger.start("owner", row.operation_id)
        except ResourceConflict:
            return None

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(admit, [0, 1]))
        admitted = [row for row in results if row is not None]
        assert len(admitted) == (2 if same_intent else 1)
        assert len({row[0] for row in admitted}) == 1
        assert sum(row[1] is not None for row in admitted) == 1
        assert ledgers[0].used("owner", "native-render.v1", 100, 200) == 1
        assert ledgers[0].used("foreign", "native-render.v1", 100, 200) == 0
    finally:
        for ledger in ledgers:
            ledger.close()


def test_restart_retains_result_and_retry_ignores_new_tier_window(tmp_path: Path) -> None:
    """A lost response reopens the same result without dispatch or a new-cycle charge."""
    path = str(tmp_path / "billing.db")
    ledger = ResourceLedger(path)
    try:
        row = ledger.reserve(intent("one"), now=110)
        worker = ledger.start("owner", row.operation_id)
        assert worker is not None
        result = ledger.finish(
            "owner", row.operation_id, worker, artifact="opaque-result", sha256="b" * 64
        )
        assert result.status == "succeeded"
    finally:
        ledger.close()
    ledger = ResourceLedger(path)
    try:
        replay = replace(intent("one"), tier="PRO", window_start=200, window_end=300, limit=10)
        assert ledger.reserve(replay, now=210) == result
        assert ledger.start("owner", row.operation_id) is None
        assert (
            ledger.finish(
                "owner", row.operation_id, worker, artifact="opaque-result", sha256="b" * 64
            )
            == result
        )
        for token, artifact in [(worker, "different"), ("wrong-worker", "opaque-result")]:
            with pytest.raises(ResourceConflict):
                ledger.finish("owner", row.operation_id, token, artifact=artifact, sha256="b" * 64)
        with pytest.raises(ResourceConflict):
            ledger.release("owner", row.operation_id, worker=worker)
        assert ledger.used("owner", "native-render.v1", 200, 300) == 0
        operations: tuple[Callable[[], object], ...] = (
            lambda: ledger.get("foreign", row.operation_id),
            lambda: ledger.start("foreign", row.operation_id),
        )
        for operation in operations:
            with pytest.raises(KeyError):
                operation()
        with pytest.raises(ResourceConflict):
            ledger.reserve(replace(intent("one"), request_sha256="c" * 64), now=210)
    finally:
        ledger.close()


def test_only_confirmed_cancellation_releases_capacity(tmp_path: Path) -> None:
    """Running work survives an owner cancellation; its worker can confirm a failed dispatch."""
    ledger = ResourceLedger(str(tmp_path / "billing.db"))
    try:
        row = ledger.reserve(intent("first"), now=110)
        assert ledger.release("owner", row.operation_id).status == "released"
        assert ledger.release("owner", row.operation_id).status == "released"
        assert ledger.reserve(intent("first"), now=110).status == "released"
        assert ledger.start("owner", row.operation_id) is None
        row = ledger.reserve(intent("second"), now=110)
        worker = ledger.start("owner", row.operation_id)
        assert worker is not None
        with pytest.raises(ResourceConflict):
            ledger.release("owner", row.operation_id)
        with pytest.raises(ResourceConflict):
            ledger.reserve(intent("third"), now=110)
        assert ledger.get("owner", row.operation_id).status == "started"
        ledger.release("owner", row.operation_id, worker=worker)
        with pytest.raises(ResourceConflict):
            ledger.finish(
                "owner", row.operation_id, worker, artifact="late-result", sha256="d" * 64
            )
        assert ledger.used("owner", "native-render.v1", 100, 200) == 0
        assert ledger.reserve(intent("third"), now=199).status == "reserved"
        with pytest.raises(ResourceConflict):
            ledger.reserve(intent("fourth"), now=200)
        assert (
            ledger.reserve(
                replace(intent("fourth"), window_start=200, window_end=300), now=200
            ).status
            == "reserved"
        )
    finally:
        ledger.close()


@pytest.mark.parametrize(
    "invalid",
    [
        lambda value: replace(value, limit=-1),
        lambda value: replace(value, units=0),
        lambda value: replace(value, window_end=100),
        lambda value: replace(value, owner=""),
        lambda value: replace(value, request_sha256="invalid"),
        lambda value: replace(value, units=True),
    ],
)
def test_invalid_admission_contracts_are_refused(
    invalid: Callable[[ResourceIntent], ResourceIntent],
) -> None:
    """Malformed policy input fails before opening or changing persistent admission."""
    with pytest.raises(ValueError):
        invalid(intent("invalid"))


def _process_admission(path: str, key: str) -> tuple[tuple[int, int], bool]:
    """Open an independent process connection and compete for the shared last unit."""
    ledger = ResourceLedger(path)
    try:
        window = ledger.technical_window("owner", now=100)
        request = replace(intent(key), window_start=window[0], window_end=window[1])
        try:
            ledger.reserve(request, now=100)
        except ResourceConflict:
            return window, False
        return window, True
    finally:
        ledger.close()


def test_processes_share_window_and_last_unit_after_restart(tmp_path: Path) -> None:
    """Independent process lifetimes share both the clock and consumed capacity."""
    path = str(tmp_path / "billing.db")
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        first = pool.submit(_process_admission, path, "first")
        second = pool.submit(_process_admission, path, "second")
        outcomes = [first.result(timeout=300), second.result(timeout=300)]
    assert {window for window, _ in outcomes} == {(100, 86500)}
    assert sum(admitted for _, admitted in outcomes) == 1
    ledger = ResourceLedger(path)
    try:
        assert ledger.technical_window("owner", now=86499) == (100, 86500)
        assert ledger.used("owner", "native-render.v1", 100, 86500) == 1
        assert ledger.technical_window("foreign", now=200) == (200, 86600)
        assert ledger.technical_window("owner", now=86500) == (86500, 172900)
        assert ledger.used("owner", "native-render.v1", 86500, 172900) == 0
        row = ledger.reserve(
            replace(intent("next"), window_start=86500, window_end=172900), now=86500
        )
        assert row.status == "reserved"
        with pytest.raises(ResourceConflict, match="precedes"):
            ledger.technical_window("owner", now=100)
        assert ledger.technical_window("owner", now=86501) == (86500, 172900)
        assert ledger.used("owner", "native-render.v1", 86500, 172900) == 1
    finally:
        ledger.close()


@pytest.mark.parametrize("owner,now", [("", 0), ("owner", -1), ("owner", True), ("owner", 2**53)])
def test_invalid_window_inputs_do_not_create_capacity(owner: str, now: int) -> None:
    """Invalid account or clock input cannot anchor or reset a technical window."""
    ledger = ResourceLedger(":memory:")
    try:
        with pytest.raises(ValueError):
            ledger.technical_window(owner, now=now)
        assert ledger.technical_window("owner", now=100) == (100, 86500)
    finally:
        ledger.close()


def test_expired_usage_retains_receipts_until_explicit_next_admission() -> None:
    """Reading an expired window reports no current units without erasing old custody."""
    ledger = ResourceLedger(":memory:")
    try:
        assert ledger.usage("owner", "native-render.v1", now=100).window_start is None
        start, end = ledger.technical_window("owner", now=100)
        row = ledger.reserve(replace(intent("old"), window_end=end), now=100)
        with pytest.raises(ResourceConflict, match="precedes"):
            ledger.usage("owner", "native-render.v1", now=start - 1)
        assert ledger.usage("owner", "native-render.v1", now=end - 1).reserved == 1
        expired = ledger.usage("owner", "native-render.v1", now=end)
        assert (expired.window_start, expired.window_end, expired.reserved) == (None, None, 0)
        assert ledger.get("owner", row.operation_id) == row
        assert ledger.used("owner", "native-render.v1", start, end) == 1
        assert ledger.technical_window("owner", now=end - 1) == (start, end)
    finally:
        ledger.close()


@pytest.mark.parametrize("limit", [0, 101, True])
def test_invalid_page_size_cannot_hide_or_mutate_receipts(limit: int) -> None:
    """Public ledger pagination refuses invalid sizes while preserving owned records."""
    ledger = ResourceLedger(":memory:")
    try:
        row = ledger.reserve(intent("page"), now=110)
        with pytest.raises(ValueError, match="page size"):
            ledger.operations("owner", "native-render.v1", limit=limit)
        assert ledger.operations("owner", "native-render.v1") == ([row], None)
    finally:
        ledger.close()


@pytest.mark.parametrize("artifact,digest", [("", "a" * 64), ("x" * 1025, "a" * 64), ("id", "bad")])
def test_invalid_result_provenance_preserves_running_capacity(artifact: str, digest: str) -> None:
    """A malformed settlement leaves the original worker able to publish valid provenance."""
    ledger = ResourceLedger(":memory:")
    try:
        row = ledger.reserve(intent("result"), now=110)
        worker = ledger.start("owner", row.operation_id)
        assert worker is not None
        with pytest.raises(ValueError, match="artifact reference"):
            ledger.finish("owner", row.operation_id, worker, artifact=artifact, sha256=digest)
        assert ledger.get("owner", row.operation_id).status == "started"
        assert ledger.used("owner", "native-render.v1", 100, 200) == 1
        assert (
            ledger.finish(
                "owner", row.operation_id, worker, artifact="retained", sha256="b" * 64
            ).status
            == "succeeded"
        )
    finally:
        ledger.close()
