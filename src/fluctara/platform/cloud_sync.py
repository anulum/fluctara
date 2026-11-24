# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud Sync
"""Cloud sync — session backup, protocol sharing, community insights."""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class SyncStatus(StrEnum):
    """Sync state of a backup; :meth:`CloudSynchronizer.backup_session` sets ``SYNCED``."""

    PENDING = "pending"
    SYNCED = "synced"
    CONFLICT = "conflict"
    ERROR = "error"


class PrivacyLevel(StrEnum):
    """Who may see a shared protocol; anonymous and public are both listed and downloadable."""

    PRIVATE = "private"
    ANONYMOUS = "anonymous"
    PUBLIC = "public"


@dataclass
class SessionBackup:
    """A user's backup of one session's data, with a 16-hex-digit SHA-256 checksum."""

    backup_id: str
    user_id: str
    session_id: str
    data: dict[str, Any]
    status: SyncStatus = SyncStatus.PENDING
    created_at: float = 0.0
    checksum: str = ""


@dataclass
class SharedProtocol:
    """A protocol shared by its author: parameters, privacy, tags, rating and downloads."""

    protocol_id: str
    name: str
    description: str
    parameters: dict[str, Any]
    author_id: str
    privacy: PrivacyLevel = PrivacyLevel.PRIVATE
    tags: list[str] = field(default_factory=list)
    rating: float = 0.0
    download_count: int = 0


class CloudSynchronizer:
    """Session backups, protocol sharing and community insights sync."""

    def __init__(self) -> None:
        """Start with no backups, shared protocols or ratings, held in memory.

        ``_lock`` guards every read and write of the backups, protocols and ratings (one
        plain lock, never nested), so a reader never iterates a dict another thread is
        changing and a rating is never kept for a protocol :meth:`forget_account` removed.
        """
        self._backups: dict[str, SessionBackup] = {}
        self._protocols: dict[str, SharedProtocol] = {}
        self._ratings: dict[str, dict[str, float]] = {}
        self._lock = threading.Lock()

    def backup_session(self, user_id: str, session_id: str, data: dict[str, Any]) -> SessionBackup:
        """Keep ``data`` as the user's backup of the session and return it, marked synced."""
        raw = json.dumps(data, sort_keys=True)
        backup = SessionBackup(
            backup_id=uuid.uuid4().hex[:12],
            user_id=user_id,
            session_id=session_id,
            data=data,
            status=SyncStatus.SYNCED,
            created_at=time.time(),
            checksum=hashlib.sha256(raw.encode()).hexdigest()[:16],
        )
        with self._lock:
            self._backups[backup.backup_id] = backup
        return backup

    def get_backups(self, user_id: str, limit: int = 50) -> list[SessionBackup]:
        """Return up to ``limit`` of the user's backups, newest first."""
        with self._lock:
            user_backups = [b for b in self._backups.values() if b.user_id == user_id]
        user_backups.sort(key=lambda b: b.created_at, reverse=True)
        return user_backups[:limit]

    def restore_backup(self, backup_id: str, user_id: str) -> dict[str, Any] | None:
        """Return a copy of the backup's data; ``None`` when missing or another user's."""
        # A backup is private to the user who created it: another user presenting
        # its id must not be able to read it back.
        with self._lock:
            backup = self._backups.get(backup_id)
        if backup is None or backup.user_id != user_id:
            return None
        return dict(backup.data)

    def share_protocol(
        self,
        author_id: str,
        name: str,
        description: str,
        parameters: dict[str, Any],
        privacy: str = "private",
        tags: list[str] | None = None,
    ) -> SharedProtocol:
        """Share a protocol at ``privacy``; ``ValueError`` for an unknown privacy level."""
        protocol = SharedProtocol(
            protocol_id=uuid.uuid4().hex[:12],
            name=name,
            description=description,
            parameters=parameters,
            author_id=author_id,
            privacy=PrivacyLevel(privacy),
            tags=tags or [],
        )
        with self._lock:
            self._protocols[protocol.protocol_id] = protocol
        return protocol

    def browse_protocols(self, tag: str | None = None, limit: int = 20) -> list[SharedProtocol]:
        """Return up to ``limit`` non-private protocols (with ``tag``), best rated first.

        The records are returned whole, ``author_id`` included, also for anonymous shares;
        :func:`protocol_listing` is the view to publish.
        """
        with self._lock:
            public = [p for p in self._protocols.values() if p.privacy != PrivacyLevel.PRIVATE]
        if tag:
            public = [p for p in public if tag in p.tags]
        public.sort(key=lambda p: p.rating, reverse=True)
        return public[:limit]

    def download_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        """Count a download and return name, description, parameters and tags; private: ``None``."""
        with self._lock:
            p = self._protocols.get(protocol_id)
            if not p or p.privacy == PrivacyLevel.PRIVATE:
                return None
            p.download_count += 1
        return {
            "name": p.name,
            "description": p.description,
            "parameters": p.parameters,
            "tags": p.tags,
        }

    def rate_protocol(self, protocol_id: str, rating: float, rater_id: str) -> bool:
        """Keep ``rater_id``'s 1–5 rating of a protocol; ``False`` when unknown or hidden.

        Each account has one rating per protocol: a repeat replaces it, and the protocol's
        ``rating`` is the mean of its accounts' ratings (since 2026-11-24; before, every call
        was blended in with a 10 % weight, so one account could move it by repeating). A
        private protocol can be rated only by its author, as only the author sees it.
        """
        if not rater_id:
            raise ValueError("a rating needs the rating account")
        if not 1.0 <= rating <= 5.0:
            raise ValueError("rating must be between 1 and 5")
        with self._lock:
            p = self._protocols.get(protocol_id)
            if not p or (p.privacy == PrivacyLevel.PRIVATE and p.author_id != rater_id):
                return False
            ratings = self._ratings.setdefault(protocol_id, {})
            ratings[rater_id] = float(rating)
            p.rating = math.fsum(ratings.values()) / len(ratings)
        return True

    def forget_account(self, user_id: str) -> int:
        """Drop the account's backups, shared protocols and ratings; return how many went.

        The protocols the account shared go with every rating of them. Its ratings of
        other protocols go too, and those protocols' means are recomputed (``0.0``, the
        unrated value, when no rating is left). The count is of backups, protocols and
        ratings removed. An empty ``user_id`` raises ``ValueError``.
        """
        if not user_id:
            raise ValueError("forgetting needs the account")
        removed = 0
        with self._lock:
            for backup_id, backup in list(self._backups.items()):
                if backup.user_id == user_id:
                    del self._backups[backup_id]
                    removed += 1
            for protocol_id, protocol in list(self._protocols.items()):
                if protocol.author_id == user_id:
                    del self._protocols[protocol_id]
                    removed += 1 + len(self._ratings.pop(protocol_id, {}))
            for protocol_id, ratings in list(self._ratings.items()):
                if ratings.pop(user_id, None) is None:
                    continue
                removed += 1
                left = self._protocols[protocol_id]
                left.rating = math.fsum(ratings.values()) / len(ratings) if ratings else 0.0
                if not ratings:
                    del self._ratings[protocol_id]
        return removed


def protocol_listing(protocol: SharedProtocol) -> dict[str, Any]:
    """The protocol as a listing publishes it: an anonymous share's ``author_id`` is ``None``.

    Until 2026-11-24 browse returned the whole record, so an anonymous share named its
    author's account to every caller. A public share still names it, as its author chose.
    """
    listing = asdict(protocol)
    if protocol.privacy == PrivacyLevel.ANONYMOUS:
        listing["author_id"] = None
    return listing
