# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal Write-Behind Persistence Tests
"""Restart-survival round-trips for the write-behind temporal segment store.

The temporal surface must not JSON-upsert per sample (hot path), so
persistence is write-behind: one ``segment`` row per ``FLUSH_EVERY`` samples
per channel (engine ``"temporal"``), a per-channel ``head`` row, and a
``channels`` registry that tells hydration what exists after a restart. These
tests pin the flush boundary, the restart hydration (analysis continues from
replayed segments), the registry-driven all-channel enumeration, the prune
window, head monotonicity, gap resilience, and concurrent ingest on a
file-backed database.

The HONESTY BOUNDARY is pinned, not hidden: samples since the last flush
boundary are lost on a crash — bounded loss ≤ ``FLUSH_EVERY`` per channel,
deliberately traded for an O(1) ingest.

Since 2026-12-01 every row is owned by its account and every id is qualified by
it: ``TestAccountRows`` pins the ownership, the separation of two accounts that
use the same channel name across a restart, the account's erasure through the
GenericStore rights component, and that the ownerless rows of the former shared
namespace are never read.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.api.v1.temporal as temporal
from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.adapters import GenericStoreRightsAdapter
from fluctara.privacy.compat_memory_erasure import erase_compat_memory_data
from fluctara.privacy.rights import RightsOperation
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.temporal.analyzer import TemporalAnalyzer
from fluctara.temporal.segments import (
    FLUSH_EVERY,
    HEAD_KIND,
    REGISTRY_KIND,
    SEGMENT_KIND,
    SEGMENTS_KEPT,
    PersistedTemporalStream,
    TemporalSegmentStore,
    TemporalStreamRetiredError,
)

_BASE = "/api/v1/temporal"
_USER = "temporal-user"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_state() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    temporal._streams.clear()
    temporal._erased.clear()
    yield
    temporal._streams.clear()
    temporal._erased.clear()


def _key(user_id: str = _USER) -> str:
    """The account qualifier of every row id."""
    return f"{len(user_id)}:{user_id}/"


def _restart() -> None:
    """A fresh process: no account working sets and no erasure fences, the same database."""
    temporal._streams.clear()
    temporal._erased.clear()


def _as(user_id: str = _USER) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _ingest_batch(client: TestClient, channel: str, values: list[float]) -> None:
    """Ingest in batches of at most 1000 values, the route's bound."""
    items = [
        {"channel": channel, "value": v, "timestamp": 1_000_000.0 + i} for i, v in enumerate(values)
    ]
    for start in range(0, len(items), temporal.MAX_INGEST_BATCH):
        r = client.post(
            f"{_BASE}/ingest/batch", json=items[start : start + temporal.MAX_INGEST_BATCH]
        )
        assert r.status_code == 200, r.text


def _rows(entity_type: str | None = None) -> dict[tuple[str, str], str | None]:
    """Every temporal row as ``(kind, id) -> owner``."""
    with _TestSession() as db:
        q = db.query(GenericStore).filter(GenericStore.engine == "temporal")
        if entity_type is not None:
            q = q.filter(GenericStore.entity_type == entity_type)
        return {(r.entity_type, r.entity_id): r.user_id for r in q.all()}


class TestFlushBoundary:
    def test_below_the_boundary_nothing_is_persisted(self) -> None:
        # 249 samples sit only in the process deque — the honesty boundary:
        # a crash here loses them all (bounded loss < FLUSH_EVERY).
        _ingest_batch(_as(), "sig", [float(i) for i in range(FLUSH_EVERY - 1)])
        assert _rows() == {}

    def test_the_boundary_sample_flushes_one_segment(self) -> None:
        client = _as()
        _ingest_batch(client, "sig", [float(i) for i in range(FLUSH_EVERY - 1)])
        r = client.post(f"{_BASE}/ingest", json={"channel": "sig", "value": 249.0})
        assert r.status_code == 200, r.text

        assert set(_rows()) == {
            (SEGMENT_KIND, f"{_key()}sig:0"),
            (HEAD_KIND, f"{_key()}sig"),
            (REGISTRY_KIND, _key()),
        }
        with _TestSession() as db:
            store = TemporalSegmentStore(_USER, db=db)
            assert store.stored_next_seq("sig") == 1
            assert store.channels() == ["sig"]
            (segment,) = store.load_recent_segments("sig")
        assert segment["seq"] == 0
        assert len(segment["values"]) == FLUSH_EVERY
        assert segment["values"][0] == 0.0
        assert segment["values"][-1] == 249.0


class TestRestartSurvival:
    def test_trend_survives_a_restart_with_bounded_loss(self) -> None:
        # 600 rising samples -> 2 flushed segments (500 samples); the 100
        # since the last boundary are LOST on restart — pinned, not hidden.
        _ingest_batch(_as(), "sig", [float(i) for i in range(600)])

        _restart()
        trend = _as().get(f"{_BASE}/trend/sig").json()
        assert trend["direction"] == "rising"
        assert temporal._get_stream(_USER).analyzer.buffer_size("sig") == 2 * FLUSH_EVERY

    def test_patterns_enumerate_registered_channels_after_a_restart(self) -> None:
        # The all-channel surfaces know a channel exists only via the registry
        # after a restart — the working set starts empty.
        import math

        values = [math.sin(2 * math.pi * i / 16) for i in range(512)]
        _ingest_batch(_as("alice"), "osc", values)

        _restart()
        patterns = _as("alice").get(f"{_BASE}/patterns").json()["patterns"]
        assert any(p["channel"] == "osc" and p["cycles"] for p in patterns)

    def test_store_level_hydration_replays_flushed_segments(self) -> None:
        _ingest_batch(_as(), "sig", [float(i) for i in range(600)])

        fresh = TemporalAnalyzer()
        stream = PersistedTemporalStream(fresh)
        with _TestSession() as db:
            stream.ensure_hydrated("sig", TemporalSegmentStore(_USER, db=db))
        values, stamps = fresh.tail("sig", 600)
        assert len(values) == 2 * FLUSH_EVERY
        assert values[0] == 0.0 and values[-1] == 499.0
        assert stamps == sorted(stamps)


class TestAccountRows:
    def test_every_row_is_owned_by_its_account(self) -> None:
        """Rows carry the account in the owner column and in the id."""
        _ingest_batch(_as("alice"), "sig", [float(i) for i in range(FLUSH_EVERY)])
        assert _rows() == {
            (SEGMENT_KIND, f"{_key('alice')}sig:0"): "alice",
            (HEAD_KIND, f"{_key('alice')}sig"): "alice",
            (REGISTRY_KIND, _key("alice")): "alice",
        }

    def test_two_accounts_keep_their_own_channel_across_a_restart(self) -> None:
        """Alice and Bob both use ``sig``; after a restart each gets back only their own values."""
        _ingest_batch(_as("alice"), "sig", [1.0] * FLUSH_EVERY)
        _ingest_batch(_as("bob"), "sig", [2.0] * (2 * FLUSH_EVERY))
        _restart()

        for user, value, count in (("alice", 1.0, FLUSH_EVERY), ("bob", 2.0, 2 * FLUSH_EVERY)):
            assert _as(user).get(f"{_BASE}/patterns").status_code == 200
            values, _ = temporal._get_stream(user).analyzer.tail("sig", 10 * FLUSH_EVERY)
            assert values == [value] * count

    def test_erasure_removes_the_accounts_rows_and_no_one_elses(self) -> None:
        """The GenericStore rights component deletes Alice's rows; Bob's stay and still read."""
        _ingest_batch(_as("alice"), "sig", [float(i) for i in range(FLUSH_EVERY)])
        _ingest_batch(_as("bob"), "sig", [float(i) for i in range(FLUSH_EVERY)])
        with _TestSession() as db:
            result = GenericStoreRightsAdapter(db).process(
                RightsOperation.ERASURE, "alice", "job-temporal"
            )
        assert result.record_count == 3
        assert temporal.erase_user_data("alice") == 1
        assert set(_rows().values()) == {"bob"}

        _restart()
        assert _as("alice").get(f"{_BASE}/trend/sig").json()["direction"] == "stable"
        assert _as("bob").get(f"{_BASE}/trend/sig").json()["direction"] == "rising"

    def test_rows_of_the_former_shared_namespace_are_never_read(self) -> None:
        """Ownerless ``segment``/``head``/``channels`` rows from before 2026-12-01 stay unread."""
        with _TestSession() as db:
            # The row writer without an owner, as the shared namespace wrote them.
            legacy = TemporalSegmentStore(_USER, db=db)
            legacy._store(
                "segment",
                "sig:0",
                {
                    "channel": "sig",
                    "seq": 0,
                    "values": [float(i) for i in range(300)],
                    "timestamps": [1_000_000.0 + i for i in range(300)],
                },
            )
            legacy._store("head", "sig", {"next_seq": 1})
            legacy._store("channels", "registry", {"channels": ["sig"]})
        assert set(_rows().values()) == {None}

        for user in ("alice", "bob"):
            cm = _as(user)
            assert cm.get(f"{_BASE}/patterns").json() == {"user_id": user, "patterns": []}
            assert cm.get(f"{_BASE}/trend/sig").json()["direction"] == "stable"
            assert temporal._get_stream(user).analyzer.buffer_size("sig") == 0


class TestAccountBoundaries:
    def test_a_store_without_an_owner_is_refused(self) -> None:
        """No row can be written or read without the account that owns it."""
        with pytest.raises(ValueError, match="needs the account"):
            TemporalSegmentStore("")

    def test_the_first_flush_after_a_restart_registers_again_without_a_duplicate(self) -> None:
        """After a restart the next flush registers the channel again, without a duplicate."""
        _ingest_batch(_as(), "sig", [float(i) for i in range(FLUSH_EVERY)])
        _restart()
        _ingest_batch(_as(), "sig", [float(i) for i in range(FLUSH_EVERY)])
        with _TestSession() as db:
            assert TemporalSegmentStore(_USER, db=db).channels() == ["sig"]
            assert TemporalSegmentStore(_USER, db=db).stored_next_seq("sig") == 2

    def test_a_stored_but_unregistered_channel_stays_within_the_bound(self) -> None:
        """A head without a registry entry is known only while the account has room for it."""
        stream = PersistedTemporalStream(TemporalAnalyzer(), max_channels=1)
        with _TestSession() as db:
            store = TemporalSegmentStore(_USER, db=db)
            store.store_segment("orphan", 0, [1.0, 2.0], [10.0, 11.0])  # no registry write
            stream.ingest("young", 5.0, 1.0, store)  # the one channel the bound allows
            stream.ensure_hydrated("orphan", store)
        assert stream.analyzer.buffer_size("orphan") == 0
        assert stream.analyzer.buffer_size("young") == 1


class TestErasureFence:
    def test_erasure_waits_for_a_flush_already_writing_and_nothing_survives_the_purge(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The erasure hook returns only after an in-flight flush commits; the purge is last."""
        writing, release = threading.Event(), threading.Event()
        real_store = TemporalSegmentStore.store_segment

        def held_store(self: TemporalSegmentStore, *args: Any, **kwargs: Any) -> None:
            if self._owner == "alice" and not writing.is_set():
                writing.set()
                release.wait(timeout=120)
            real_store(self, *args, **kwargs)

        monkeypatch.setattr(TemporalSegmentStore, "store_segment", held_store)
        _ingest_batch(_as("bob"), "sig", [float(i) for i in range(FLUSH_EVERY)])
        responses: dict[str, int] = {}

        def alice_batch() -> None:
            body = [
                {"channel": "sig", "value": float(i), "timestamp": 1_000_000.0 + i}
                for i in range(FLUSH_EVERY + 10)
            ]
            responses["alice"] = _as("alice").post(f"{_BASE}/ingest/batch", json=body).status_code

        writer = threading.Thread(target=alice_batch)
        writer.start()
        assert writing.wait(timeout=120)
        eraser = threading.Thread(target=erase_compat_memory_data, args=("alice",))
        eraser.start()
        # Release the flush only after the fence stands: before it the batch would be stored whole.
        deadline = time.monotonic() + 120
        while _as("alice").get(f"{_BASE}/trend/sig").status_code != 410:
            assert time.monotonic() < deadline, "the erasure never refused the account"
            time.sleep(0.01)
        eraser.join(timeout=0.5)
        assert eraser.is_alive(), "the erasure hook must wait for the flush already writing"
        release.set()
        eraser.join(timeout=120)
        writer.join(timeout=120)
        assert not eraser.is_alive()
        # The admitted batch could not take its samples after the flush: the stream was retired.
        assert responses == {"alice": 410}
        assert _as("alice").get(f"{_BASE}/trend/sig").status_code == 410

        with _TestSession() as db:
            GenericStoreRightsAdapter(db).process(RightsOperation.ERASURE, "alice", "job-fence")
        assert set(_rows().values()) == {"bob"}
        assert _as("bob").get(f"{_BASE}/trend/sig").json()["direction"] == "rising"

    def test_a_flush_that_reaches_a_retired_stream_writes_nothing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Retirement between taking a sample and flushing it keeps the flush from writing."""
        stream = PersistedTemporalStream(TemporalAnalyzer())
        real_state = stream._state_for_ingest
        with _TestSession() as db:
            store = TemporalSegmentStore(_USER, db=db)
            for i in range(FLUSH_EVERY - 1):
                stream.ingest("sig", float(i), float(i), store)

            def retire_then_state(channel: str, s: TemporalSegmentStore) -> Any:
                stream.retire()
                return real_state(channel, s)

            monkeypatch.setattr(stream, "_state_for_ingest", retire_then_state)
            stream.ingest("sig", 249.0, 249.0, store)
            with pytest.raises(TemporalStreamRetiredError):
                stream.ingest("sig", 250.0, 250.0, store)
        assert _rows() == {}


class TestPruneWindow:
    def test_live_segments_stay_bounded_at_the_window(self) -> None:
        # One full window + one segment: the flush of seq 40 prunes seq 0.
        n = (SEGMENTS_KEPT + 1) * FLUSH_EVERY
        _ingest_batch(_as(), "sig", [float(i) for i in range(n)])

        segments = _rows(SEGMENT_KIND)
        assert len(segments) == SEGMENTS_KEPT
        assert (SEGMENT_KIND, f"{_key()}sig:0") not in segments
        assert (SEGMENT_KIND, f"{_key()}sig:{SEGMENTS_KEPT}") in segments
        with _TestSession() as db:
            assert TemporalSegmentStore(_USER, db=db).stored_next_seq("sig") == SEGMENTS_KEPT + 1
        assert temporal._get_stream(_USER).analyzer.buffer_size("sig") == 10_000


class TestHeadMonotonicity:
    def test_a_stale_flush_cannot_regress_the_head(self) -> None:
        # Two racing flushes can commit out of order; the slower (older) one
        # must not lower the head or hydration would miss the newest segment.
        with _TestSession() as db:
            store = TemporalSegmentStore(_USER, db=db)
            store.store_segment("sig", 5, [1.0], [1.0])
            assert store.stored_next_seq("sig") == 6
            store.store_segment("sig", 4, [2.0], [2.0])
            assert store.stored_next_seq("sig") == 6


class TestHydrationResilience:
    def test_a_missing_segment_in_the_range_is_skipped(self) -> None:
        with _TestSession() as db:
            store = TemporalSegmentStore(_USER, db=db)
            store.store_segment("sig", 0, [1.0, 2.0], [10.0, 11.0])
            store.store_segment("sig", 1, [3.0, 4.0], [12.0, 13.0])
            store.store_segment("sig", 2, [5.0, 6.0], [14.0, 15.0])
            assert store._delete_owned(SEGMENT_KIND, f"{_key()}sig:1", _USER) is True

        fresh = TemporalAnalyzer()
        stream = PersistedTemporalStream(fresh)
        with _TestSession() as db:
            stream.ensure_hydrated("sig", TemporalSegmentStore(_USER, db=db))
        values, _ = fresh.tail("sig", 10)
        assert values == [1.0, 2.0, 5.0, 6.0]

    def test_a_never_flushed_channel_hydrates_to_nothing(self) -> None:
        fresh = TemporalAnalyzer()
        stream = PersistedTemporalStream(fresh)
        with _TestSession() as db:
            store = TemporalSegmentStore(_USER, db=db)
            stream.ensure_hydrated("ghost", store)
            stream.ensure_hydrated("ghost", store)  # idempotent second call
        assert fresh.buffer_size("ghost") == 0


class TestConcurrentIngest:
    def test_parallel_ingest_to_one_channel_loses_no_sample(self, tmp_path: Path) -> None:
        # Store-level pin on a FILE-backed database with a session per thread:
        # append + counter + boundary snapshot run under the channel lock, so
        # eight writers serialise and every sample lands in exactly one
        # segment — an unlocked counter could skip or double a boundary.
        engine = create_engine(sqlite_url_for_path(f"{tmp_path}/temporal.db"))
        Base.metadata.create_all(bind=engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        analyzer = TemporalAnalyzer()
        stream = PersistedTemporalStream(analyzer)
        per_thread = FLUSH_EVERY // 2

        def _ingest(worker: int) -> None:
            with session_factory() as db:
                store = TemporalSegmentStore(_USER, db=db)
                for i in range(per_thread):
                    value = float(worker * per_thread + i)
                    stream.ingest("sig", value, 1_000_000.0 + value, store)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_ingest, range(8)))

        total = 8 * per_thread  # 4 × FLUSH_EVERY — four full segments
        assert analyzer.buffer_size("sig") == total
        with session_factory() as db:
            store = TemporalSegmentStore(_USER, db=db)
            assert store.stored_next_seq("sig") == 4
            segments = store.load_recent_segments("sig")
        assert [len(s["values"]) for s in segments] == [FLUSH_EVERY] * 4
        flushed = [v for s in segments for v in s["values"]]
        assert sorted(flushed) == [float(v) for v in range(total)]
