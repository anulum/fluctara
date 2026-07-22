# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cloud Sync
"""Tests for the cloud synchronizer.

Covers session backup with checksum and per-user listing, restore with the
not-found return, protocol sharing, browsing that excludes private protocols
with a tag filter, download of public protocols with the private and
not-found guards, and the rating moving average with the not-found return.
The engine is pure in-memory state with no Rust path.
"""

from __future__ import annotations

from fluctara.platform.cloud_sync import CloudSynchronizer
from tests.unit._optional import must


class TestBackups:
    def test_backup_and_restore(self) -> None:
        eng = CloudSynchronizer()
        backup = eng.backup_session("u1", "s1", {"score": 80})
        assert backup.status.value == "synced"
        assert len(backup.checksum) == 16
        assert eng.restore_backup(backup.backup_id, "u1") == {"score": 80}

    def test_restore_not_found(self) -> None:
        assert CloudSynchronizer().restore_backup("bad", "u1") is None

    def test_restore_rejects_a_different_user(self) -> None:
        # The backup id is not a bearer capability: only its owner can restore it.
        eng = CloudSynchronizer()
        backup = eng.backup_session("owner", "s1", {"score": 80})
        assert eng.restore_backup(backup.backup_id, "intruder") is None
        assert eng.restore_backup(backup.backup_id, "owner") == {"score": 80}

    def test_get_backups_filtered_by_user(self) -> None:
        eng = CloudSynchronizer()
        eng.backup_session("u1", "s1", {})
        eng.backup_session("u2", "s2", {})
        assert len(eng.get_backups("u1")) == 1


class TestProtocols:
    def test_share_and_browse(self) -> None:
        eng = CloudSynchronizer()
        eng.share_protocol("u1", "Public", "d", {}, privacy="public", tags=["focus"])
        eng.share_protocol("u2", "Private", "d", {}, privacy="private")
        public = eng.browse_protocols()
        assert [p.name for p in public] == ["Public"]

    def test_browse_tag_filter(self) -> None:
        eng = CloudSynchronizer()
        eng.share_protocol("u1", "A", "d", {}, privacy="public", tags=["focus"])
        eng.share_protocol("u1", "B", "d", {}, privacy="public", tags=["sleep"])
        assert [p.name for p in eng.browse_protocols(tag="sleep")] == ["B"]

    def test_download_public(self) -> None:
        eng = CloudSynchronizer()
        p = eng.share_protocol("u1", "Pub", "desc", {"hz": 10}, privacy="public")
        downloaded = eng.download_protocol(p.protocol_id)
        assert must(downloaded)["name"] == "Pub"
        assert eng._protocols[p.protocol_id].download_count == 1

    def test_download_private_or_missing_returns_none(self) -> None:
        eng = CloudSynchronizer()
        private = eng.share_protocol("u1", "Priv", "d", {}, privacy="private")
        assert eng.download_protocol(private.protocol_id) is None
        assert eng.download_protocol("bad") is None

    def test_rate_protocol(self) -> None:
        eng = CloudSynchronizer()
        p = eng.share_protocol("u1", "P", "d", {}, privacy="public")
        assert eng.rate_protocol(p.protocol_id, 5.0) is True
        assert eng._protocols[p.protocol_id].rating > 0
        assert eng.rate_protocol("bad", 5.0) is False
