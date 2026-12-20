# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Temporal Segment Persistence
"""Write-behind segment persistence for the temporal signal stream.

The temporal surface ingests per-sample (single + batch) into the calling
account's own :class:`~fluctara.temporal.analyzer.TemporalAnalyzer`, whose
10 000-deep deques are the hot working set — a JSON upsert per sample would put a database
round-trip on that hot path, so persistence is **write-behind**: every
:data:`FLUSH_EVERY` samples per channel, one ``segment`` row (the chunk of
values + timestamps since the previous boundary) is stored in the ORM
``GenericStore`` (engine ``"temporal"``), and on the first access to a channel
after a process start its deque is hydrated from the newest
:data:`SEGMENTS_KEPT` segments. Segments older than the in-memory window are
pruned at flush time, so the store holds at most :data:`SEGMENTS_KEPT` rows
per channel, and an account keeps at most :data:`MAX_CHANNELS_PER_ACCOUNT`
channels.

Account isolation (since 2026-12-01)
------------------------------------
Every row is owned: ``GenericStore.user_id`` is the account, every read is an
owner-scoped load, and every row id is qualified by the account, so two
accounts using the same channel name never share a row. Account erasure
deletes these rows through the GenericStore rights component.

Until 2026-12-01 channels were one global namespace, and the rows written then
(kinds ``segment``, ``head`` and ``channels``, see :data:`LEGACY_KINDS`) carry
no owner. A channel label is chosen by the client and is not evidence of
ownership, so those rows are never read: no account gets them back until they
are deliberately handled.

Honesty boundary (bounded loss, not full durability)
----------------------------------------------------
Samples ingested since the last flush boundary live only in the process deque:
a crash or redeploy loses **at most** :data:`FLUSH_EVERY` samples per channel
(including a young channel that never reached its first flush). This module
deliberately trades that bounded loss for an O(1) ingest hot path — it must
not be described as fully durable. With several worker processes each holds
its own working set (a pre-existing property of the in-memory analyser,
unchanged by persistence).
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

#: Channels one account may keep. A channel beyond it is refused before any state is made.
MAX_CHANNELS_PER_ACCOUNT = 16

#: Row kinds of the account-scoped stream.
SEGMENT_KIND = "account_segment"
HEAD_KIND = "account_head"
REGISTRY_KIND = "account_channels"

#: Ownerless row kinds of the shared namespace before 2026-12-01; never read.
LEGACY_KINDS = ("segment", "head", "channels")


class TemporalChannelLimitError(ValueError):
    """An account asked for a channel beyond :data:`MAX_CHANNELS_PER_ACCOUNT`."""


class TemporalStreamRetiredError(RuntimeError):
    """The account's stream was retired by erasure; nothing more is taken or written."""


class TemporalSegmentStore(PersistentEngineMixin):
    """One account's ORM persistence of flushed signal segments (engine ``"temporal"``).

    Three entity kinds, every row owned by ``owner``, with ids qualified by
    ``key = f"{len(owner)}:{owner}/"``, which no two accounts share:
    ``(SEGMENT_KIND, f"{key}{channel}:{seq}")`` holds one flushed chunk,
    ``(HEAD_KIND, f"{key}{channel}")`` holds the channel's next segment sequence
    number, and ``(REGISTRY_KIND, key)`` lists every channel of the account that
    ever flushed — hydration's answer to "which channels exist?" after a restart.
    """

    _engine_name = "temporal"

    _seal_at_rest = True

    """These rows are a person's own signal history; they are sealed at rest."""

    def __init__(self, owner: str, db: Session | None = None) -> None:
        """Bind the segment store to ``owner`` and an optional SQLAlchemy session."""
        if not owner:
            raise ValueError("a temporal segment store needs the account that owns it")
        self._owner = owner
        self._key = f"{len(owner)}:{owner}/"
        self._init_persistent(db)

    def _channel_id(self, channel: str) -> str:
        """Return the account-qualified id of one channel."""
        return self._key + channel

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
        channel : str
            Signal name the chunk belongs to.
        seq : int
            Monotone per-channel segment number (embedded in the row id).
        values : list[float]
            The chunk — exactly the samples since the previous boundary.
        timestamps : list[float]
            The chunk — exactly the samples since the previous boundary.
        """
        self._store(
            SEGMENT_KIND,
            f"{self._channel_id(channel)}:{seq}",
            {"channel": channel, "seq": seq, "values": values, "timestamps": timestamps},
            user_id=self._owner,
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

        self._mutate(
            HEAD_KIND,
            self._channel_id(channel),
            _lift,
            user_id=self._owner,
            create_default=lambda: {"next_seq": 0},
        )

    def stored_next_seq(self, channel: str) -> int:
        """Return the channel's next segment number; ``0`` when never flushed."""
        head = self._load_owned(HEAD_KIND, self._channel_id(channel), self._owner)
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
            segment = self._load_owned(
                SEGMENT_KIND, f"{self._channel_id(channel)}:{seq}", self._owner
            )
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

        self._mutate(
            REGISTRY_KIND,
            self._key,
            _add,
            user_id=self._owner,
            create_default=lambda: {"channels": []},
        )

    def channels(self) -> list[str]:
        """Every channel of the account that ever flushed a segment, in first-flush order."""
        registry = self._load_owned(REGISTRY_KIND, self._key, self._owner)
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
        self._delete_owned(SEGMENT_KIND, f"{self._channel_id(channel)}:{seq}", self._owner)


@dataclass
class _ChannelState:
    """Per-channel write-behind state, held with the account's deques."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    unflushed: int = 0
    next_seq: int = 0
    hydrated: bool = False
    # Registry write done in THIS process — deliberately not inferred from a
    # stored head at hydration, so the first flush after a restart re-registers
    # idempotently and heals a crash that landed between segment and registry.
    registered: bool = False


class PersistedTemporalStream:
    """Glue between one account's analyser and its segment store.

    Owns the per-channel flush counters, sequence numbers and hydration flags;
    every route-level ingest and read goes through it with a request-scoped
    :class:`TemporalSegmentStore` of the same account. All mutations of one
    channel's state happen under that channel's lock, so concurrent ingests
    serialise and every sample lands in exactly one segment.

    The account's channels are the ones it ever flushed (read from its registry
    once per process) plus the young ones ingested since. A read of any other
    name creates no state, and an ingest that would make the account's
    channels exceed ``max_channels`` raises :class:`TemporalChannelLimitError`
    before anything is created.
    """

    def __init__(
        self, analyzer: TemporalAnalyzer, *, max_channels: int = MAX_CHANNELS_PER_ACCOUNT
    ) -> None:
        """Wrap ``analyzer`` with per-channel write-behind state and a channel ceiling."""
        self._analyzer = analyzer
        self._max_channels = max_channels
        self._states: dict[str, _ChannelState] = {}
        self._states_lock = threading.Lock()
        self._registry_loaded = False
        # Erasure fence: once retired, no ingest is taken and no flush starts; ``retire``
        # waits for the flushes already writing. Both checks share this condition's lock.
        self._writers = threading.Condition()
        self._retired = False
        self._flushes_in_flight = 0

    @property
    def analyzer(self) -> TemporalAnalyzer:
        """The account's analyser, whose buffers this stream fills and persists."""
        return self._analyzer

    def _load_registry_locked(self, store: TemporalSegmentStore) -> None:
        """Know every flushed channel once per process; caller holds the registry lock."""
        if self._registry_loaded:
            return
        for channel in store.channels():
            self._states.setdefault(channel, _ChannelState())
        self._registry_loaded = True

    def _known_state(self, channel: str, store: TemporalSegmentStore) -> _ChannelState | None:
        """One channel's state, or ``None`` when the account has no such channel.

        A channel flushed just before a crash that came ahead of its registry write has an
        owned head but no registry entry. It is the account's own, so it is known (within
        the bound) and hydrates; the next flush registers it again.
        """
        with self._states_lock:
            self._load_registry_locked(store)
            state = self._states.get(channel)
        if state is not None or store.stored_next_seq(channel) == 0:
            return state
        with self._states_lock:
            state = self._states.get(channel)
            if state is None and len(self._states) < self._max_channels:
                state = _ChannelState()
                self._states[channel] = state
            return state

    def _state_for_ingest(self, channel: str, store: TemporalSegmentStore) -> _ChannelState:
        """One channel's state, made when new and within the bound.

        Parameters
        ----------
        channel : str
            Name of the channel receiving the next observation.
        store : TemporalSegmentStore
            Persistence service for the account's records.

        Returns
        -------
        _ChannelState
            Channel state ready to accept the observation.

        Raises
        ------
        TemporalChannelLimitError
            When a new channel would make the account's channels exceed the bound.
        """
        with self._states_lock:
            self._load_registry_locked(store)
            state = self._states.get(channel)
            if state is None:
                if len(self._states) >= self._max_channels:
                    raise TemporalChannelLimitError(
                        f"an account keeps at most {self._max_channels} temporal channels"
                    )
                state = _ChannelState()
                self._states[channel] = state
            return state

    def reserve(self, channels: set[str], store: TemporalSegmentStore) -> None:
        """Admit a batch's channels as one step: all of them, or none, before any ingest.

        The check and the creation of the new channels' state happen under one lock, so a
        concurrent request sees this batch's channels as taken and cannot make a later item
        of it exceed the bound.

        Parameters
        ----------
        channels : set[str]
            Distinct channels that must fit within the account limit together.
        store : TemporalSegmentStore
            Persistence service for the account's records.

        Raises
        ------
        TemporalChannelLimitError
            When the account's channels and the new ones together exceed the bound.

        Notes
        -----
        ``TemporalStreamRetiredError`` — When erasure has retired the stream.
        """
        self._refuse_if_retired()
        with self._states_lock:
            self._load_registry_locked(store)
            new = channels.difference(self._states)
            if len(self._states) + len(new) > self._max_channels:
                raise TemporalChannelLimitError(
                    f"an account keeps at most {self._max_channels} temporal channels"
                )
            for channel in new:
                self._states[channel] = _ChannelState()

    def _refuse_if_retired(self) -> None:
        """Raise when erasure has retired this stream."""
        with self._writers:
            if self._retired:
                raise TemporalStreamRetiredError("the account's temporal data is being erased")

    def retire(self) -> None:
        """Take nothing more, and wait until every flush already writing has committed.

        Called by account erasure before the owned rows are purged, so that no flush can
        recreate a row after the purge.
        """
        with self._writers:
            self._retired = True
            while self._flushes_in_flight:
                self._writers.wait()

    def channels(self, store: TemporalSegmentStore) -> list[str]:
        """List channels by first use within each group, flushed before young."""
        with self._states_lock:
            self._load_registry_locked(store)
            return list(self._states)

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
        """Hydrate one channel before a read touches its buffer; an unknown one is left alone."""
        state = self._known_state(channel, store)
        if state is None:
            return
        with state.lock:
            self._hydrate_locked(state, channel, store)

    def ensure_all_hydrated(self, store: TemporalSegmentStore) -> None:
        """Replay all stored channels into the account's analyser.

        After a restart, pattern, rhythm, optimum and forecast queries need the
        analyser buffers populated before they enumerate channels.
        """
        for channel in self.channels(store):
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
        self._refuse_if_retired()
        state = self._state_for_ingest(channel, store)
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
        with self._writers:
            if self._retired:
                return  # erasure retired the stream while this sample was taken: no write
            self._flushes_in_flight += 1
        try:
            store.store_segment(channel, seq, values, stamps)
            if register:
                store.register_channel(channel)
                state.registered = True
            store.prune_segment(channel, seq - SEGMENTS_KEPT)
        finally:
            with self._writers:
                self._flushes_in_flight -= 1
                self._writers.notify_all()
