# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Per-account retention for the compatibility API
"""Bound records kept by compatibility routes between requests.

The caller holds the store's lock across validation, insertion and any linked
retirements. Check a proposed replacement before modifying the live record.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping, MutableMapping

from fastapi import HTTPException

RECORDS_PER_ACCOUNT = 16
"""Default number of records of one kind a caller can keep in a server process."""

RECORD_BYTES = 64 * 1024
"""Largest variable record, measured as JSON in UTF-8."""


def checked[T](candidate: T) -> T:
    """Return a record that fits, or reject the write before it changes the store.

    Parameters
    ----------
    candidate : T
        Complete JSON value to keep, including prior fields for a merge.

    Returns
    -------
    T
        The original value, without a second copy of its nested fields.

    Raises
    ------
    HTTPException
        The record exceeds 64 KiB or cannot be represented as finite JSON.
    """
    try:
        size = len(json.dumps(candidate, ensure_ascii=False, allow_nan=False).encode())
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "A stored record must be finite JSON") from exc
    if size > RECORD_BYTES:
        raise HTTPException(422, "A stored record may use at most 64 KiB of UTF-8 JSON")
    return candidate


def keep_latest[K, V](
    records: dict[K, V], key: K, value: V, *, limit: int = RECORDS_PER_ACCOUNT
) -> K | None:
    """Keep a validated value in one account's dictionary, newest write last."""
    records.pop(key, None)
    records[key] = value
    if len(records) <= limit:
        return None
    oldest = next(iter(records))
    del records[oldest]
    return oldest


class AccountOrder[K]:
    """Track write order when the records belong to different shared objects.

    Keys are record identifiers or tuples of identifiers. A missing retirement
    is represented by None. The caller removes the expired key from its parent.
    """

    def __init__(self, limit: int = RECORDS_PER_ACCOUNT) -> None:
        """Set the most keys each account may retain."""
        self._limit = limit
        self._keys: dict[str, dict[K, None]] = {}

    def add(self, user_id: str, key: K) -> K | None:
        """Record a write and return the key it displaced, if any."""
        return keep_latest(self._keys.setdefault(user_id, {}), key, None, limit=self._limit)

    def discard(self, user_id: str, key: K) -> None:
        """Forget one key when its parent or the record itself goes away."""
        order = self._keys.get(user_id)
        if order is not None:
            order.pop(key, None)
            if not order:
                del self._keys[user_id]

    def keys_for(self, user_id: str) -> tuple[K, ...]:
        """Return the retained keys, oldest write first."""
        return tuple(self._keys.get(user_id, ()))

    def forget(self, user_id: str) -> tuple[K, ...]:
        """Remove one account and return all its outstanding keys."""
        return tuple(self._keys.pop(user_id, ()))

    def clear(self) -> None:
        """Release every key in this index."""
        self._keys.clear()


class AccountRecords[K, V](MutableMapping[K, V]):
    """Look up globally named records and retire the oldest write of each owner.

    An account's write and its erasure visit only that account's keys. Removing
    an item also removes its place in the order. The optional callback releases
    dependent records when the limit retires their parent.
    """

    def __init__(
        self,
        owner: Callable[[K, V], str],
        retire: Callable[[K, V], object] | None = None,
        *,
        limit: int = RECORDS_PER_ACCOUNT,
    ) -> None:
        """Start with no entries and a way to identify their account."""
        self._owner = owner
        self._retire = retire
        self._entries: dict[K, tuple[str, V]] = {}
        self._order: AccountOrder[K] = AccountOrder(limit)

    def __getitem__(self, key: K) -> V:
        """Find a record without extending its lifetime on a read."""
        return self._entries[key][1]

    def __setitem__(self, key: K, value: V) -> None:
        """Publish a validated record and release the oldest one if needed."""
        user_id = self._owner(key, value)
        if key in self._entries:
            del self[key]
        self._entries[key] = user_id, value
        oldest = self._order.add(user_id, key)
        if oldest is not None:
            _, previous = self._entries.pop(oldest)
            if self._retire is not None:
                self._retire(oldest, previous)

    def __delitem__(self, key: K) -> None:
        """Drop the record, its order entry and any empty account index."""
        user_id, _ = self._entries.pop(key)
        self._order.discard(user_id, key)

    def __iter__(self) -> Iterator[K]:
        """Iterate over the retained identifiers in write order."""
        return iter(self._entries)

    def __len__(self) -> int:
        """Return the total number of retained records."""
        return len(self._entries)

    def keys_for(self, user_id: str) -> tuple[K, ...]:
        """Snapshot an account's keys so that erasure can safely remove them."""
        return self._order.keys_for(user_id)

    def discard(self, user_id: str, matches: Callable[[V], bool]) -> int:
        """Remove matching children of one account and return their count."""
        removed = 0
        for key in self.keys_for(user_id):
            if matches(self[key]):
                del self[key]
                removed += 1
        return removed

    def values_for(self, user_id: str) -> tuple[V, ...]:
        """Return one owner's records in oldest-to-newest order."""
        return tuple(self[key] for key in self.keys_for(user_id))


def owners_of[K, V](
    records: dict[K, V], retire_children: Callable[[K, str], object] | None = None
) -> AccountRecords[K, str]:
    """Track owners outside the wire record and retire the paired data with them."""

    def retire(key: K, owner: str) -> None:
        """Remove the record whose owner entry just expired."""
        del records[key]
        if retire_children is not None:
            retire_children(key, owner)

    return AccountRecords(lambda _, owner: owner, retire)


class AccountLinks[T]:
    """Keep one contribution per writer and target, limited by the writer.

    The target index supports totals and averages. The reverse index lets a
    writer retire a contribution without a scan of other people's records.
    """

    def __init__(self) -> None:
        """Start with no contributions or targets."""
        self._targets: dict[str, dict[str, T]] = {}
        self._writers: AccountOrder[str] = AccountOrder()

    def put(self, writer: str, target: str, value: T) -> str | None:
        """Replace a contribution and return the older target that lost one, if any."""
        self._targets.setdefault(target, {})[writer] = value
        oldest = self._writers.add(writer, target)
        if oldest is not None:
            self._remove(writer, oldest)
        return oldest

    def _remove(self, writer: str, target: str) -> None:
        """Remove one writer from a target and release an empty target."""
        rows = self._targets[target]
        del rows[writer]
        if not rows:
            del self._targets[target]

    def for_writer(self, writer: str) -> list[T]:
        """List one account's contributions in write order."""
        return [self._targets[key][writer] for key in self._writers.keys_for(writer)]

    def for_target(self, target: str) -> Mapping[str, T]:
        """Return retained values on one target, indexed by contributor."""
        return self._targets.get(target, {})

    def values(self) -> Iterator[T]:
        """Iterate over all retained values for an aggregate across targets."""
        for rows in self._targets.values():
            yield from rows.values()

    def drop_target(self, target: str) -> None:
        """Remove all contributions to an item that has itself gone away."""
        for writer in self._targets.pop(target, {}):
            self._writers.discard(writer, target)

    def forget(self, writer: str) -> tuple[str, ...]:
        """Erase the writer's contributions and identify totals to recompute."""
        affected = self._writers.forget(writer)
        for target in affected:
            self._remove(writer, target)
        return affected

    def clear(self) -> None:
        """Clear both directions of the index together."""
        self._targets.clear()
        self._writers.clear()


class AccountHistory[T]:
    """A history with an independent retention window for each writer."""

    def __init__(self) -> None:
        """Start with no history for any account."""
        self._entries: dict[str, list[T]] = {}

    def append(self, user_id: str, record: T) -> None:
        """Append a validated record, making room within the writer's history."""
        entries = self._entries.setdefault(user_id, [])
        entries.append(record)
        del entries[:-RECORDS_PER_ACCOUNT]

    def for_account(self, user_id: str) -> tuple[T, ...]:
        """Return one account's retained history, oldest first."""
        return tuple(self._entries.get(user_id, ()))

    def discard(self, user_id: str, matches: Callable[[T], bool]) -> int:
        """Drop the records that follow a retiring parent."""
        entries = self._entries.get(user_id)
        if entries is None:
            return 0
        before = len(entries)
        entries[:] = [row for row in entries if not matches(row)]
        if not entries:
            del self._entries[user_id]
        return before - len(entries)

    def forget(self, user_id: str) -> int:
        """Remove this account and return its number of retained entries."""
        return len(self._entries.pop(user_id, ()))

    def __iter__(self) -> Iterator[T]:
        """Yield the retained entries grouped by account."""
        for records in self._entries.values():
            yield from records

    def clear(self) -> None:
        """Release all account histories."""
        self._entries.clear()
