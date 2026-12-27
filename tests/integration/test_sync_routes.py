# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud Sync Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/sync`` route module.

Drives the real cloud-sync HTTP surface through ``TestClient`` against the live
``CloudSynchronizer`` singleton (no mocks): session backup/restore scoped to the
caller, protocol sharing with privacy levels, community browse/download, and
rating. Asserts the real response bodies and every error branch (missing
backup/protocol -> 404, private protocol not downloadable/browsable, rating out
of range -> 422). Cross-user backup isolation lives in ``test_sync_authz.py``;
this file pins the functional contract and the owner's own happy path.
"""

from __future__ import annotations

import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1 import sync
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(subject: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return c


class TestBackupRestore:
    def test_backup_returns_synced_record_with_checksum(self) -> None:
        c = _client("sync_backup")
        r = c.post(
            "/api/v1/sync/backup",
            json={"session_id": "sess-1", "data": {"k": "v", "n": 3}},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["session_id"] == "sess-1"
        assert body["status"] == "synced"
        assert len(body["backup_id"]) == 12
        assert len(body["checksum"]) == 16
        assert body["data"] == {"k": "v", "n": 3}

    def test_backups_lists_only_own_newest_first(self) -> None:
        c = _client("sync_list")
        first = c.post("/api/v1/sync/backup", json={"session_id": "s-a", "data": {"i": 1}}).json()[
            "backup_id"
        ]
        second = c.post("/api/v1/sync/backup", json={"session_id": "s-b", "data": {"i": 2}}).json()[
            "backup_id"
        ]

        r = c.get("/api/v1/sync/backups")
        assert r.status_code == 200
        ids = [b["backup_id"] for b in r.json()["backups"]]
        assert first in ids and second in ids
        # newest-first ordering: the later backup precedes the earlier one
        assert ids.index(second) < ids.index(first)

    def test_owner_restores_own_backup(self) -> None:
        c = _client("sync_restore")
        bid = c.post(
            "/api/v1/sync/backup",
            json={"session_id": "s", "data": {"secret": 42}},
        ).json()["backup_id"]
        r = c.get(f"/api/v1/sync/restore/{bid}")
        assert r.status_code == 200
        assert r.json()["data"] == {"secret": 42}

    def test_restore_unknown_id_is_404(self) -> None:
        r = _client("sync_restore_missing").get("/api/v1/sync/restore/deadbeef0000")
        assert r.status_code == 404

    def test_backup_missing_session_id_is_422(self) -> None:
        r = _client("sync_bad").post("/api/v1/sync/backup", json={"data": {}})
        assert r.status_code == 422

    @pytest.mark.parametrize("limit", [0, -1, 201])
    def test_backups_limit_outside_1_to_200_is_422(self, limit: int) -> None:
        """A backups ``limit`` off 1–200 is refused (``-1`` used to drop the oldest backup)."""
        r = _client("sync_backups_limit").get("/api/v1/sync/backups", params={"limit": limit})
        assert r.status_code == 422


class TestShareBrowseDownload:
    def test_share_then_browse_and_download(self) -> None:
        c = _client("sync_share")
        shared = c.post(
            "/api/v1/sync/share",
            json={
                "name": "Alpha Focus",
                "description": "focus protocol",
                "parameters": {"beat": 10.0},
                "tags": ["focus", "study"],
            },
        )
        assert shared.status_code == 200
        pid = shared.json()["protocol_id"]

        # default privacy is "anonymous" -> appears in the public browse
        listed = c.get("/api/v1/sync/browse")
        assert listed.status_code == 200
        assert pid in [p["protocol_id"] for p in listed.json()["protocols"]]

        # tag filter narrows to the tagged protocol
        by_tag = c.get("/api/v1/sync/browse", params={"tag": "study"})
        assert pid in [p["protocol_id"] for p in by_tag.json()["protocols"]]

        dl = c.get(f"/api/v1/sync/download/{pid}")
        assert dl.status_code == 200
        assert dl.json()["name"] == "Alpha Focus"
        assert dl.json()["parameters"] == {"beat": 10.0}

    def test_private_protocol_is_not_browsable_or_downloadable(self) -> None:
        c = _client("sync_private")
        pid = c.post(
            "/api/v1/sync/share",
            json={"name": "Secret", "privacy": "private"},
        ).json()["protocol_id"]

        browsable = [p["protocol_id"] for p in c.get("/api/v1/sync/browse").json()["protocols"]]
        assert pid not in browsable
        assert c.get(f"/api/v1/sync/download/{pid}").status_code == 404

    def test_download_unknown_id_is_404(self) -> None:
        r = _client("sync_dl_missing").get("/api/v1/sync/download/nope00000000")
        assert r.status_code == 404

    def test_an_anonymous_share_is_listed_without_its_author(self) -> None:
        """Browse names a public share's author, not an anonymous one's; the share reply does."""
        author = _client("sync_anon_author")
        quiet = author.post("/api/v1/sync/share", json={"name": "Quiet", "tags": ["anon-author"]})
        assert quiet.json()["author_id"] == "sync_anon_author"
        loud = author.post(
            "/api/v1/sync/share",
            json={"name": "Loud", "privacy": "public", "tags": ["anon-author"]},
        )
        assert loud.status_code == 200
        reader = _client("sync_anon_reader")
        listed = {
            p["name"]: p
            for p in reader.get("/api/v1/sync/browse", params={"tag": "anon-author"}).json()[
                "protocols"
            ]
        }
        assert listed["Quiet"]["author_id"] is None
        assert listed["Quiet"]["privacy"] == "anonymous"
        assert listed["Quiet"]["protocol_id"] == quiet.json()["protocol_id"]
        assert listed["Loud"]["author_id"] == "sync_anon_author"

    @pytest.mark.parametrize("privacy", ["secret", "PUBLIC", ""])
    def test_an_unknown_privacy_is_422(self, privacy: str) -> None:
        """An unknown privacy level is refused, not a 500, and nothing is listed."""
        c = _client("sync_bad_privacy")
        r = c.post(
            "/api/v1/sync/share",
            json={"name": "Bad", "privacy": privacy, "tags": ["bad-privacy"]},
        )
        assert r.status_code == 422
        problem = r.json()["detail"][0]
        assert problem["loc"] == ["body", "privacy"]
        assert problem["msg"] == "Input should be 'private', 'anonymous' or 'public'"
        assert c.get("/api/v1/sync/browse", params={"tag": "bad-privacy"}).json()["protocols"] == []

    @pytest.mark.parametrize("limit", [0, -1, 101])
    def test_browse_limit_outside_1_to_100_is_422(self, limit: int) -> None:
        """A browse ``limit`` off 1–100 is refused (``-1`` used to drop the last protocol)."""
        r = _client("sync_browse_limit").get("/api/v1/sync/browse", params={"limit": limit})
        assert r.status_code == 422


class TestRate:
    """``POST /api/v1/sync/rate``: one rating per account, shown as the accounts' mean."""

    def test_rate_updates_visible_rating(self) -> None:
        """Browse shows the rating; a repeat replaces it and another account's is averaged in."""
        c = _client("sync_rate")
        pid = c.post(
            "/api/v1/sync/share",
            json={"name": "Rateable", "tags": ["rate-me"]},
        ).json()["protocol_id"]

        r = c.post("/api/v1/sync/rate", json={"protocol_id": pid, "rating": 5.0})
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        def rating() -> float:
            """The protocol's rating as browse lists it."""
            listed = c.get("/api/v1/sync/browse", params={"tag": "rate-me"}).json()["protocols"]
            return float(next(p for p in listed if p["protocol_id"] == pid)["rating"])

        assert rating() == 5.0
        # One rating per account: a repeat replaces it; another account's rating is averaged in.
        assert (
            c.post("/api/v1/sync/rate", json={"protocol_id": pid, "rating": 1}).status_code == 200
        )
        assert rating() == 1.0
        other = _client("sync_rate_other")
        assert (
            other.post("/api/v1/sync/rate", json={"protocol_id": pid, "rating": 4.0}).status_code
            == 200
        )
        assert rating() == 2.5

    def test_a_private_protocol_is_rated_only_by_its_author(self) -> None:
        """Another account gets 404 for a private protocol, as if it did not exist."""
        author = _client("sync_rate_private_author")
        pid = author.post("/api/v1/sync/share", json={"name": "Mine", "privacy": "private"}).json()[
            "protocol_id"
        ]
        stranger = _client("sync_rate_private_stranger")
        assert (
            stranger.post("/api/v1/sync/rate", json={"protocol_id": pid, "rating": 1.0}).status_code
            == 404
        )
        assert (
            author.post("/api/v1/sync/rate", json={"protocol_id": pid, "rating": 4.0}).status_code
            == 200
        )

    def test_a_boolean_rating_is_422(self) -> None:
        """A JSON boolean is refused, not read as a rating of 1."""
        r = _client("sync_rate_bool").post(
            "/api/v1/sync/rate", json={"protocol_id": "x", "rating": True}
        )
        assert r.status_code == 422

    def test_rate_unknown_protocol_is_404(self) -> None:
        r = _client("sync_rate_missing").post(
            "/api/v1/sync/rate", json={"protocol_id": "missing00000", "rating": 3.0}
        )
        assert r.status_code == 404

    def test_rate_out_of_range_is_422(self) -> None:
        r = _client("sync_rate_bad").post(
            "/api/v1/sync/rate", json={"protocol_id": "x", "rating": 9.0}
        )
        assert r.status_code == 422


class TestErasure:
    """``sync.erase_user_data``: the account's sync data goes, other accounts' stays."""

    def test_erasure_drops_the_accounts_data_and_recomputes_means(self) -> None:
        """Backups, shares and ratings of the account go; a mean it was part of is recomputed."""
        gone = _client("sync_erase_gone")
        other = _client("sync_erase_other")
        third = _client("sync_erase_third")
        backup_id = gone.post(
            "/api/v1/sync/backup", json={"session_id": "s1", "data": {"a": 1}}
        ).json()["backup_id"]

        def share(client: TestClient, name: str, privacy: str) -> str:
            """Share a protocol tagged for this test and return its id."""
            body = {"name": name, "privacy": privacy, "tags": ["erase-me"]}
            return str(client.post("/api/v1/sync/share", json=body).json()["protocol_id"])

        own = share(gone, "Gone", "public")
        share(gone, "Gone private", "private")
        kept = share(other, "Kept", "public")
        solo = share(other, "Solo", "public")
        for client, pid, rating in (
            (gone, kept, 5),
            (third, kept, 1),
            (gone, solo, 4),
            (other, own, 2),
        ):
            body = {"protocol_id": pid, "rating": rating}
            assert client.post("/api/v1/sync/rate", json=body).status_code == 200

        # One backup, two protocols, the one rating of its protocol and its two ratings.
        assert sync.erase_user_data("sync_erase_gone") == 6

        assert gone.get("/api/v1/sync/backups").json()["backups"] == []
        assert gone.get(f"/api/v1/sync/restore/{backup_id}").status_code == 404
        assert gone.get(f"/api/v1/sync/download/{own}").status_code == 404
        listed = other.get("/api/v1/sync/browse", params={"tag": "erase-me"}).json()["protocols"]
        assert {p["name"]: p["rating"] for p in listed} == {"Kept": 1.0, "Solo": 0.0}
        assert sync.erase_user_data("sync_erase_gone") == 0

    def test_a_process_that_never_used_sync_holds_nothing(self) -> None:
        """In a fresh process the engine is never made, so erasure answers 0."""
        script = "from fluctara.api.v1 import sync; print(sync.erase_user_data('anyone'))"
        result = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, timeout=120
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "0"
