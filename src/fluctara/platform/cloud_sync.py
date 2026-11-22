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
import time
import uuid
from dataclasses import dataclass, field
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
        """Start with no backups and no shared protocols, held in memory."""
        self._backups: dict[str, SessionBackup] = {}
        self._protocols: dict[str, SharedProtocol] = {}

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
        self._backups[backup.backup_id] = backup
        return backup

    def get_backups(self, user_id: str, limit: int = 50) -> list[SessionBackup]:
        """Return up to ``limit`` of the user's backups, newest first."""
        user_backups = [b for b in self._backups.values() if b.user_id == user_id]
        user_backups.sort(key=lambda b: b.created_at, reverse=True)
        return user_backups[:limit]

    def restore_backup(self, backup_id: str, user_id: str) -> dict[str, Any] | None:
        """Return a copy of the backup's data; ``None`` when missing or another user's."""
        # A backup is private to the user who created it: another user presenting
        # its id must not be able to read it back.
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
        self._protocols[protocol.protocol_id] = protocol
        return protocol

    def browse_protocols(self, tag: str | None = None, limit: int = 20) -> list[SharedProtocol]:
        """Return up to ``limit`` non-private protocols (with ``tag``), best rated first.

        The records are returned whole, ``author_id`` included, also for anonymous shares.
        """
        public = [p for p in self._protocols.values() if p.privacy != PrivacyLevel.PRIVATE]
        if tag:
            public = [p for p in public if tag in p.tags]
        public.sort(key=lambda p: p.rating, reverse=True)
        return public[:limit]

    def download_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        """Count a download and return name, description, parameters and tags; private: ``None``."""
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

    def rate_protocol(self, protocol_id: str, rating: float) -> bool:
        """Blend a 0–5 rating into the protocol's (10 % weight); ``False`` when unknown."""
        p = self._protocols.get(protocol_id)
        if not p:
            return False
        # Exponential moving average
        p.rating = p.rating * 0.9 + max(0, min(5, rating)) * 0.1
        return True
