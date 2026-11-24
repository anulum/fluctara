# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Marketplace ORM Engine
"""Tests for the ORM-backed plugin store.

Covers developer registration with revenue stats, plugin publishing,
versioning, slug lookup and search across query/category/pricing filters,
featured and trending listings, install/uninstall with user-install
listings, reviews with helpful votes (per-voter dedup via the review_vote
claim entity, idempotent repeats, no voter leak), collections, and the
not-found returns
across every developer- and plugin-bound operation. Each test runs against a
fresh in-memory SQLite database via the PersistentEngineMixin.
"""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, GenericStore
from fluctara.marketplace.orm_store import ORMPluginStore
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _engine() -> ORMPluginStore:
    return ORMPluginStore(db=_db())


class TestORMMarketplaceDevelopers:
    def test_register_and_stats(self) -> None:
        eng = _engine()
        d = must(eng.register_developer("u1", "Dev", tier="pro"))
        did = d["developer_id"]
        assert d["tier"] == "pro"
        assert len(eng.list_developers()) == 1
        assert must(eng.get_developer(did))["display_name"] == "Dev"
        stats = eng.developer_revenue_stats(did)
        assert must(stats)["total_revenue"] == 0

    def test_developer_not_found(self) -> None:
        eng = _engine()
        assert eng.get_developer("bad") is None
        assert eng.developer_revenue_stats("bad") is None


class TestORMMarketplacePlugins:
    def _published(self, eng: Any) -> Any:
        d = must(eng.register_developer("u1", "Dev"))
        return eng.publish_plugin(d["developer_id"], "Focus Tool", "A focus plugin", tags=["am"])

    def test_publish_version_and_lookup(self) -> None:
        db = _db()
        eng = ORMPluginStore(db=db)
        d = must(eng.register_developer("u1", "Dev"))
        p = must(eng.publish_plugin(d["developer_id"], "Focus Tool", "A focus plugin", tags=["am"]))
        pid = p["plugin_id"]
        assert p["slug"] == "focus-tool"
        assert must(eng.get_developer(d["developer_id"]))["plugin_count"] == 1
        assert must(eng.developer_revenue_stats(d["developer_id"]))["plugin_count"] == 1
        ver = eng.add_version(pid, "2.0", changelog="fixes")
        assert must(ver)["version"] == "2.0"
        assert must(eng.get_plugin(pid))["version"] == "2.0"
        versions = must(eng.list_versions(pid))
        assert [v["version"] for v in versions] == ["1.0.0", "2.0"]
        assert eng.list_versions("missing") is None
        assert must(eng.get_plugin_by_slug("focus-tool"))["plugin_id"] == pid
        assert eng.get_plugin_by_slug("missing") is None
        # Legacy pre-index plugin row (stored without a plugin_slug index row) still resolves
        # and is backfilled rather than shadowed if a new plugin shares its name.
        db.add(
            GenericStore(
                engine="marketplace",
                entity_type="plugin",
                entity_id="mention-pid-0002",
                data_json=json.dumps(
                    {
                        "plugin_id": "mention-pid-0002",
                        "slug": "other-slug",
                        "tags": ["legacy-slug"],
                    }
                ),
            )
        )
        db.add(
            GenericStore(
                engine="marketplace",
                entity_type="plugin",
                entity_id="legacy-pid-00001",
                data_json=json.dumps({"plugin_id": "legacy-pid-00001", "slug": "legacy-slug"}),
            )
        )
        db.commit()
        assert must(eng.get_plugin_by_slug("legacy-slug"))["plugin_id"] == "legacy-pid-00001"
        shadow_attempt = must(eng.publish_plugin(d["developer_id"], "Legacy Slug", "new"))
        assert shadow_attempt["slug"] == "legacy-slug-1"
        assert must(eng.get_plugin_by_slug("legacy-slug"))["plugin_id"] == "legacy-pid-00001"
        assert (
            must(eng.get_plugin_by_slug("legacy-slug-1"))["plugin_id"]
            == shadow_attempt["plugin_id"]
        )
        # In-memory fallback (db=None) also disambiguates duplicate slugs cleanly.
        mem = ORMPluginStore(db=None)
        md = must(mem.register_developer("u1", "Dev"))
        mp1 = must(mem.publish_plugin(md["developer_id"], "Mem Tool", "D"))
        mp2 = must(mem.publish_plugin(md["developer_id"], "Mem Tool", "D"))
        assert (mp1["slug"], mp2["slug"]) == ("mem-tool", "mem-tool-1")

    def test_search_filters(self) -> None:
        eng = _engine()
        self._published(eng)
        assert len(eng.search_plugins(query="focus")) == 1
        assert len(eng.search_plugins(query="nomatch")) == 0
        assert len(eng.search_plugins(category="other")) == 1
        assert len(eng.search_plugins(category="games")) == 0
        assert len(eng.search_plugins(pricing="free")) == 1
        assert len(eng.search_plugins(pricing="paid")) == 0

    def test_featured_and_trending(self) -> None:
        eng = _engine()
        self._published(eng)
        assert len(eng.featured_plugins()) == 1
        assert len(eng.trending_plugins()) == 1

    def test_plugin_not_found(self) -> None:
        eng = _engine()
        assert eng.publish_plugin("bad", "T", "D") is None
        assert eng.add_version("bad", "1.0") is None
        assert eng.get_plugin("bad") is None
        assert eng.install_plugin("bad", "u") is None
        assert eng.add_review("bad", "u", 5) is None


class TestORMMarketplaceInstalls:
    def test_install_uninstall_cycle(self) -> None:
        db = _db()
        eng = ORMPluginStore(db=db)
        d = must(eng.register_developer("u1", "Dev"))
        p = must(eng.publish_plugin(d["developer_id"], "Tool", "D"))
        pid = must(p)["plugin_id"]
        inst = eng.install_plugin(pid, "u2")
        assert must(inst)["plugin_id"] == pid
        assert eng.install_plugin(pid, "u2") is None
        assert must(eng.get_plugin(pid))["installs"] == 1
        assert len(eng.list_user_installs("u2")) == 1
        assert eng.uninstall_plugin(pid, "u2") is True
        assert must(eng.get_plugin(pid))["installs"] == 0
        assert eng.uninstall_plugin(pid, "u2") is False
        # Legacy random-keyed install row (predating composite keying) still blocks duplicate
        # install and is cleanly removed by uninstall.
        db.add(
            GenericStore(
                engine="marketplace",
                entity_type="install",
                entity_id="legacy-inst-0001",
                user_id="u3",
                data_json=json.dumps(
                    {"install_id": "legacy-inst-0001", "plugin_id": pid, "user_id": "u3"}
                ),
            )
        )
        db.commit()
        assert eng.install_plugin(pid, "u3") is None
        assert eng.uninstall_plugin(pid, "u3") is True
        assert eng.uninstall_plugin(pid, "u3") is False

    def test_uninstall_non_installed_plugin_scans_past_others(self) -> None:
        eng = _engine()
        d = must(eng.register_developer("u1", "Dev"))
        a = eng.publish_plugin(d["developer_id"], "A", "D")
        b = eng.publish_plugin(d["developer_id"], "B", "D")
        eng.install_plugin(must(a)["plugin_id"], "u2")  # only A installed by u2
        # Uninstalling B scans past the A install (no match) and returns False.
        assert eng.uninstall_plugin(must(b)["plugin_id"], "u2") is False

    def test_reviews(self) -> None:
        db = _db()
        eng = ORMPluginStore(db=db)
        d = must(eng.register_developer("u1", "Dev"))
        p = must(eng.publish_plugin(d["developer_id"], "Tool", "D"))
        pid = must(p)["plugin_id"]
        for bad in (0, 6, True, False):
            with pytest.raises(ValueError, match="rating"):
                eng.add_review(pid, "u2", bad)
        review = must(eng.add_review(pid, "u2", 2, title="Honest"))
        assert review["rating"] == 2
        assert must(eng.get_plugin(pid))["rating"] == 2.0
        assert must(eng.get_plugin(pid))["rating_count"] == 1
        assert len(eng.list_reviews(pid)) == 1
        assert eng.vote_helpful(review["review_id"], "u3") is True
        assert eng.vote_helpful("bad", "u3") is None
        # Repeated reviews by the same account update in place instead of stuffing rating_count.
        first_spam = must(eng.add_review(pid, "spammer", 5, title="S1"))
        for i in range(8):
            repeat = must(eng.add_review(pid, "spammer", 5, title=f"S{i + 2}"))
            assert repeat["review_id"] == first_spam["review_id"]
        assert must(eng.get_plugin(pid))["rating"] == 3.5
        assert must(eng.get_plugin(pid))["rating_count"] == 2
        assert len(eng.list_reviews(pid)) == 2
        # Updating a review keeps its helpful_votes and recomputes the plugin mean.
        updated = must(eng.add_review(pid, "u2", 4, title="Revised"))
        assert updated["review_id"] == review["review_id"]
        assert updated["helpful_votes"] == 1
        assert must(eng.get_plugin(pid))["rating"] == 4.5
        assert must(eng.get_plugin(pid))["rating_count"] == 2
        # Legacy duplicate reviews for the same (plugin, user) collapse into one on re-review.
        for dup_id in ("leg-rev-1", "leg-rev-2"):
            db.add(
                GenericStore(
                    engine="marketplace",
                    entity_type="review",
                    entity_id=dup_id,
                    user_id="legacy-user",
                    data_json=json.dumps(
                        {
                            "review_id": dup_id,
                            "plugin_id": pid,
                            "user_id": "legacy-user",
                            "rating": 1,
                            "title": "",
                            "body": "",
                            "helpful_votes": 0,
                        }
                    ),
                )
            )
        db.commit()
        collapsed = must(eng.add_review(pid, "legacy-user", 3, title="Merged"))
        assert collapsed["review_id"] in {"leg-rev-1", "leg-rev-2"}
        assert must(eng.get_plugin(pid))["rating_count"] == 3
        assert must(eng.get_plugin(pid))["rating"] == 4.0

    def test_vote_helpful_dedups_per_voter(self) -> None:
        eng = _engine()
        d = must(eng.register_developer("u1", "Dev"))
        p = must(eng.publish_plugin(d["developer_id"], "Tool", "D"))
        rid = must(eng.add_review(p["plugin_id"], "u2", 4))["review_id"]
        # First vote counts; the same voter's repeat is idempotent (False, no bump).
        assert eng.vote_helpful(rid, "u3") is True
        assert eng.vote_helpful(rid, "u3") is False
        assert must(eng._load("review", rid))["helpful_votes"] == 1
        # A different voter still counts — dedup is per (review, voter).
        assert eng.vote_helpful(rid, "u4") is True
        assert must(eng._load("review", rid))["helpful_votes"] == 2

    def test_vote_helpful_claim_entity_and_no_voter_leak(self) -> None:
        eng = _engine()
        d = must(eng.register_developer("u1", "Dev"))
        p = must(eng.publish_plugin(d["developer_id"], "Tool", "D"))
        rid = must(eng.add_review(p["plugin_id"], "u2", 4))["review_id"]
        eng.vote_helpful(rid, "voter-secret")
        # The claim is its own entity keyed {review_id}:{voter_id}...
        claim = eng._load("review_vote", f"{rid}:voter-secret")
        assert must(claim)["review_id"] == rid
        assert must(claim)["voter_id"] == "voter-secret"
        assert must(claim)["voted_at"] and must(claim)["nonce"]
        # ...and voter identities never surface in review payloads.
        (listed,) = eng.list_reviews(must(p)["plugin_id"])
        assert listed["helpful_votes"] == 1
        assert "voter-secret" not in repr(listed)


class TestORMMarketplaceCollections:
    def test_collections(self) -> None:
        eng = _engine()
        c = eng.create_collection("Best", description="Top picks", plugin_ids=["p1"])
        assert must(eng.get_collection(c["collection_id"]))["name"] == "Best"
        assert len(eng.list_collections()) == 1
        assert eng.get_collection("bad") is None


class TestORMMarketplacePerformance:
    """Plugin publishing and search persist on the marketplace path."""

    def test_publish_and_search_budget(self) -> None:
        eng = _engine()
        d = must(eng.register_developer("u1", "Dev"))
        did = d["developer_id"]
        start = time.perf_counter()
        for i in range(200):
            eng.publish_plugin(did, f"Plugin {i}", "desc")
        eng.search_plugins(query="plugin", limit=20)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"marketplace orm too slow: {elapsed:.3f}s"
