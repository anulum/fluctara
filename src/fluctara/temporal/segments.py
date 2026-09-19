# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal Segment Persistence
"""Write-behind segment persistence for the temporal signal stream.

The temporal surface ingests per-sample (single + batch) into a process-global
:class:`~fluctara.temporal.analyzer.TemporalAnalyzer` whose 10 000-deep deques
are the hot working set — a JSON upsert per sample would put a database
round-trip on that hot path, so persistence is **write-behind**: every
:data:`FLUSH_EVERY` samples per channel, one ``segment`` row (the chunk of
values + timestamps since the previous boundary) is stored in the ORM
``GenericStore`` (engine ``"temporal"``), and on the first access to a channel
after a process start its deque is hydrated from the newest
:data:`SEGMENTS_KEPT` segments. Segments older than the in-memory window are
pruned at flush time, so the store holds at most :data:`SEGMENTS_KEPT` rows
per channel.

Honesty boundary (bounded loss, not full durability)
----------------------------------------------------
Samples ingested since the last flush boundary live only in the process deque:
a crash or redeploy loses **at most** :data:`FLUSH_EVERY` samples per channel
(including a young channel that never reached its first flush). This module
deliberately trades that bounded loss for an O(1) ingest hot path — it must
not be described as fully durable. Channels are a global un-owned namespace by
the route contract, so no row carries an owner; and with several worker
processes each holds its own working set (a pre-existing property of the
in-memory analyzer, unchanged by persistence).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fluctara.db.persistent import PersistentEngineMixin

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.temporal.analyzer import TemporalAnalyzer

#: Samples per channel between two flush boundaries — one ``segment`` row each.
FLUSH_EVERY = 250

#: In-memory window per channel; must match ``SignalBuffer``'s deque ``maxlen``.
WINDOW_SAMPLES = 10_000

#: Segments needed to rebuild a full window — the retention bound per channel.
SEGMENTS_KEPT = WINDOW_SAMPLES // FLUSH_EVERY


class TemporalSegmentStore(PersistentEngineMixin):
    """ORM persistence of flushed signal segments (engine ``"temporal"``).

    Three entity kinds, none owner-scoped (channels are global by contract):
    ``("segment", f"{channel}:{seq}")`` holds one flushed chunk,
    ``("head", channel)`` holds the channel's next segment sequence number,
    and ``("channels", "registry")`` lists every channel that ever flushed —
    hydration's answer to "which channels exist?" after a restart.
    """

    _engine_name = "temporal"

    _seal_at_rest = True

    """These rows are a person's own signal history; they are sealed at rest."""

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    def store_segment(
        self,
        channel: str,
        seq: int,
        values: list[float],
        timestamps: list[float],
    ) -> None:
        """Persist one flushed chunk and advance the channel head.

        The segment row is written before the head, so a crash between the two
        leaves the head at the previous value and the new segment invisible —
        the next flush reuses the same ``seq`` and overwrites it (upsert), so
        the sequence never gaps.

        Parameters
        ----------
        channel:
            Signal name the chunk belongs to.
        seq:
            Monotone per-channel segment number (embedded in the row id).
        values, timestamps:
            The chunk — exactly the samples since the previous boundary.
        """
        self._store(
            "segment",
            f"{channel}:{seq}",
            {"channel": channel, "seq": seq, "values": values, "timestamps": timestamps},
        )
        self._advance_head(channel, seq + 1)

    def _advance_head(self, channel: str, next_seq: int) -> None:
        """Lift the channel head to ``next_seq``, never lowering it.

        Two racing flushes can commit out of order; a plain upsert would let
        the slower (older) flush regress the head and hydration would then
        miss the newest segment. The max() under :meth:`_mutate`'s per-key
        lock keeps the head monotone.
        """

        def _lift(current: dict[str, Any]) -> dict[str, Any]:
            current["next_seq"] = max(int(current["next_seq"]), next_seq)
            return current

        self._mutate("head", channel, _lift, create_default=lambda: {"next_seq": 0})

    def stored_next_seq(self, channel: str) -> int:
        """Return the channel's next segment number; ``0`` when never flushed."""
        head = self._load("head", channel)
        return int(head["next_seq"]) if head else 0

    def load_recent_segments(self, channel: str) -> list[dict[str, Any]]:
        """Load the newest segments of one channel, oldest first.

        Reads the head, then the up-to-:data:`SEGMENTS_KEPT` exact segment ids
        below it — no prefix scan, so channel names need no escaping. A row
        missing from the range (e.g. removed by hand) is skipped rather than
        raising: hydration recovers whatever survives.
        """
        last = self.stored_next_seq(channel)
        segments: list[dict[str, Any]] = []
        for seq in range(max(0, last - SEGMENTS_KEPT), last):
            segment = self._load("segment", f"{channel}:{seq}")
            if segment is not None:
                segments.append(segment)
        return segments

    def register_channel(self, channel: str) -> None:
        """Add ``channel`` to the registry row; a no-op when already listed."""

        def _add(current: dict[str, Any]) -> dict[str, Any] | None:
            listed: list[str] = current["channels"]
            if channel in listed:
                return None  # abort — nothing to write
            listed.append(channel)
            return current

        self._mutate("channels", "registry", _add, create_default=lambda: {"channels": []})

    def channels(self) -> list[str]:
        """Every channel that ever flushed a segment, in first-flush order."""
        registry = self._load("channels", "registry")
        return list(registry["channels"]) if registry else []

    def prune_segment(self, channel: str, seq: int) -> None:
        """Delete the segment that just left the in-memory window.

        Called once per flush with ``seq = flushed_seq - SEGMENTS_KEPT``; a
        negative ``seq`` (window not yet full) and an already-absent row are
        both no-ops. One prune per flush keeps the live set bounded without a
        range scan.
        """
        if seq < 0:
            return
        self._delete("segment", f"{channel}:{seq}")


@dataclass
class _ChannelState:
    """Per-channel write-behind state, process-global like the deques."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    unflushed: int = 0
    next_seq: int = 0
    hydrated: bool = False
    # Registry write done in THIS process — deliberately not inferred from a
    # stored head at hydration, so the first flush after a restart re-registers
    # idempotently and heals a crash that landed between segment and registry.
    registered: bool = False


class PersistedTemporalStream:
    """Glue between the process-global analyzer and the segment store.

    Owns the per-channel flush counters, sequence numbers and hydration flags;
    every route-level ingest and read goes through it with a request-scoped
    :class:`TemporalSegmentStore`. All mutations of one channel's state happen
    under that channel's lock, so concurrent ingests serialise and every
    sample lands in exactly one segment.
    """

    def __init__(self, analyzer: TemporalAnalyzer) -> None:
        self._analyzer = analyzer
        self._states: dict[str, _ChannelState] = {}
        self._states_lock = threading.Lock()

    def _state(self, channel: str) -> _ChannelState:
        """Get-or-create one channel's state under the registry lock."""
        with self._states_lock:
            state = self._states.get(channel)
            if state is None:
                state = _ChannelState()
                self._states[channel] = state
            return state

    def _hydrate_locked(
        self, state: _ChannelState, channel: str, store: TemporalSegmentStore
    ) -> None:
        """Fill the channel's deque from the store; caller holds the lock.

        Runs once per channel per process: replays the surviving recent
        segments (oldest first, so the deque ends newest) and adopts the
        stored next sequence number. The flag is set only after success, so a
        failed hydration is retried by the next request.
        """
        if state.hydrated:
            return
        next_seq = store.stored_next_seq(channel)
        if next_seq > 0:
            for segment in store.load_recent_segments(channel):
                for value, stamp in zip(segment["values"], segment["timestamps"], strict=True):
                    self._analyzer.ingest(channel, value, stamp)
        state.next_seq = next_seq
        state.hydrated = True

    def ensure_hydrated(self, channel: str, store: TemporalSegmentStore) -> None:
        """Hydrate one channel before a read touches its buffer."""
        state = self._state(channel)
        with state.lock:
            self._hydrate_locked(state, channel, store)

    def ensure_all_hydrated(self, store: TemporalSegmentStore) -> None:
        """Hydrate every registered channel — the all-channel read surfaces
        (patterns / rhythms / optimal / forecast) enumerate the analyzer's
        buffers, which after a restart are empty until this replay."""
        for channel in store.channels():
            self.ensure_hydrated(channel, store)

    def ingest(
        self, channel: str, value: float, timestamp: float, store: TemporalSegmentStore
    ) -> None:
        """Append one sample; flush a segment at every boundary.

        The append, counter and boundary snapshot run under the channel lock
        (O(1) plus an O(:data:`FLUSH_EVERY`) slice once per boundary); the
        database writes happen outside it — distinct sequence numbers mean two
        racing flushes touch different rows, and the head only moves forward.
        """
        state = self._state(channel)
        with state.lock:
            self._hydrate_locked(state, channel, store)
            self._analyzer.ingest(channel, value, timestamp)
            state.unflushed += 1
            if state.unflushed < FLUSH_EVERY:
                return
            values, stamps = self._analyzer.tail(channel, FLUSH_EVERY)
            seq = state.next_seq
            state.next_seq += 1
            state.unflushed = 0
            register = not state.registered
        store.store_segment(channel, seq, values, stamps)
        if register:
            store.register_channel(channel)
            state.registered = True
        store.prune_segment(channel, seq - SEGMENTS_KEPT)
