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
not-found guards, the one-rating-per-account mean with the private,
not-found and scale guards, the published listing that hides an anonymous
share's author, forgetting an account, and erasure running beside readers
and writers in other threads.
The engine is pure in-memory state with no Rust path.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable

import pytest

from fluctara.platform.cloud_sync import CloudSynchronizer, protocol_listing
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

    def test_rate_protocol_keeps_one_rating_per_account(self) -> None:
        """A repeat replaces the account's rating; the protocol shows the accounts' mean."""
        eng = CloudSynchronizer()
        p = eng.share_protocol("u1", "P", "d", {}, privacy="public")
        assert eng.rate_protocol(p.protocol_id, 5.0, "u2") is True
        assert eng.rate_protocol(p.protocol_id, 2.0, "u2") is True
        assert eng.rate_protocol(p.protocol_id, 4.0, "u3") is True
        assert [x.rating for x in eng.browse_protocols()] == [3.0]
        assert eng.rate_protocol("bad", 5.0, "u2") is False

    def test_a_private_protocol_is_rated_only_by_its_author(self) -> None:
        """Another account cannot rate a private protocol; its author can."""
        eng = CloudSynchronizer()
        p = eng.share_protocol("u1", "P", "d", {}, privacy="private")
        assert eng.rate_protocol(p.protocol_id, 1.0, "u2") is False
        assert eng.rate_protocol(p.protocol_id, 4.0, "u1") is True

    @pytest.mark.parametrize(("rating", "rater"), [(4.0, ""), (0.5, "u2"), (5.5, "u2")])
    def test_a_rating_needs_an_account_and_the_scale(self, rating: float, rater: str) -> None:
        """An empty account or a rating off the 1–5 scale is refused."""
        eng = CloudSynchronizer()
        p = eng.share_protocol("u1", "P", "d", {}, privacy="public")
        with pytest.raises(ValueError):
            eng.rate_protocol(p.protocol_id, rating, rater)

    def test_the_listing_hides_only_an_anonymous_authors_account(self) -> None:
        """An anonymous share is listed with ``author_id`` ``None``; a public one keeps it."""
        eng = CloudSynchronizer()
        anon = eng.share_protocol("u1", "A", "d", {"hz": 6}, privacy="anonymous", tags=["t"])
        public = eng.share_protocol("u1", "P", "d", {}, privacy="public")
        listing = protocol_listing(anon)
        assert listing["author_id"] is None
        assert listing["parameters"] == {"hz": 6} and listing["tags"] == ["t"]
        assert protocol_listing(public)["author_id"] == "u1"
        assert anon.author_id == "u1"


class TestForgetAccount:
    """``forget_account`` drops one account's backups, protocols and ratings."""

    def test_forgetting_counts_what_went_and_recomputes_means(self) -> None:
        """Its records go, the means it was part of are recomputed, others' records stay."""
        eng = CloudSynchronizer()
        eng.backup_session("u1", "s1", {"a": 1})
        kept_backup = eng.backup_session("u2", "s1", {"b": 2})
        own = eng.share_protocol("u1", "Own", "d", {}, privacy="public")
        kept = eng.share_protocol("u2", "Kept", "d", {}, privacy="public")
        solo = eng.share_protocol("u2", "Solo", "d", {}, privacy="public")
        assert eng.rate_protocol(own.protocol_id, 3.0, "u2")
        assert eng.rate_protocol(kept.protocol_id, 5.0, "u1")
        assert eng.rate_protocol(kept.protocol_id, 2.0, "u3")
        assert eng.rate_protocol(solo.protocol_id, 4.0, "u1")

        assert eng.forget_account("u1") == 5
        assert eng.get_backups("u1") == []
        assert eng.get_backups("u2") == [kept_backup]
        assert eng.download_protocol(own.protocol_id) is None
        assert {p.name: p.rating for p in eng.browse_protocols()} == {"Kept": 2.0, "Solo": 0.0}
        assert eng.rate_protocol(own.protocol_id, 4.0, "u2") is False
        assert eng.forget_account("u1") == 0

    def test_forgetting_needs_an_account(self) -> None:
        """An empty account id is refused rather than matching nothing silently."""
        with pytest.raises(ValueError):
            CloudSynchronizer().forget_account("")


class TestConcurrency:
    """FastAPI runs these methods in its thread pool, so they meet in parallel threads."""

    def test_forgetting_beside_readers_and_writers_never_breaks_a_read(self) -> None:
        """Readers, writers and erasure run at once; none fails and nothing of u1 is left."""
        eng = CloudSynchronizer()
        errors: list[BaseException] = []

        def repeat(work: Callable[[int], object], times: int) -> Callable[[], None]:
            """A thread body running ``work`` ``times`` times and keeping any error."""

            def body() -> None:
                """Run the work, recording the first error instead of losing it."""
                try:
                    for i in range(times):
                        work(i)
                except BaseException as exc:
                    errors.append(exc)

            return body

        def write(i: int) -> None:
            """Back up, share and rate as u1 and u2."""
            eng.backup_session("u1", f"s{i}", {"i": i})
            shared = eng.share_protocol("u1", f"P{i}", "d", {}, privacy="public")
            eng.rate_protocol(shared.protocol_id, 4.0, "u2")
            eng.share_protocol("u2", f"Q{i}", "d", {}, privacy="anonymous")

        def read(i: int) -> None:
            """List backups and protocols, and restore and download what is listed."""
            for backup in eng.get_backups("u1", limit=50):
                eng.restore_backup(backup.backup_id, "u1")
            for listed in eng.browse_protocols(limit=50):
                eng.download_protocol(listed.protocol_id)

        bodies = [
            repeat(write, 300),
            repeat(write, 300),
            repeat(read, 600),
            repeat(read, 600),
            repeat(lambda i: eng.forget_account("u1"), 600),
        ]
        threads = [threading.Thread(target=body) for body in bodies]
        previous = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        finally:
            sys.setswitchinterval(previous)

        assert errors == []
        eng.forget_account("u1")
        assert eng.get_backups("u1") == []
        assert {p.author_id for p in eng.browse_protocols(limit=1000)} <= {"u2"}
