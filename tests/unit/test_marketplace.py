# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Marketplace
"""Tests for the plugin marketplace.

Covers developer registration across tiers, lookup and listing, plugin
publishing with slug deduplication and the missing-developer guard, version
addition with its not-found guard, search by query, category and pricing,
featured and trending listings, install/uninstall with the not-found,
idempotent and not-installed paths, reviews with rating clamping and the
not-found guard, helpful votes (per-voter dedup, idempotent repeats, the
not-found tri-state, and the no-voter-leak guarantee), the rating-recalc
guard, collections, and developer revenue stats with its unknown-developer
guard.
"""

from __future__ import annotations

from fluctara.marketplace.plugins import PluginMarketplace
from tests.unit._optional import must


def test_register_developer() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev One")
    assert dev.developer_id
    assert dev.display_name == "Dev One"
    assert dev.revenue_share_pct == 70.0


def test_a_requested_verified_tier_is_only_recorded() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Pro Dev", tier="verified")
    assert dev.verified is False
    assert dev.revenue_share_pct == 70.0
    assert (dev.tier, dev.requested_tier) == ("free", "verified")


def test_get_developer() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    result = eng.get_developer(dev.developer_id)
    assert result is not None
    assert eng.get_developer("nonexistent") is None


def test_publish_plugin() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "My Plugin", "A great plugin", category="audio")
    assert plugin is not None
    assert plugin.status == "published"
    assert plugin.slug == "my-plugin"


def test_publish_requires_developer() -> None:
    eng = PluginMarketplace()
    result = eng.publish_plugin("nonexistent", "Plugin", "desc")
    assert result is None


def test_slug_deduplication() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    p1 = eng.publish_plugin(dev.developer_id, "Test Plugin", "d1")
    p2 = eng.publish_plugin(dev.developer_id, "Test Plugin", "d2")
    assert must(p1).slug != must(p2).slug


def test_get_plugin_by_slug() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "Audio FX", "desc")
    result = eng.get_plugin_by_slug(must(plugin).slug)
    assert result is not None
    assert result["name"] == "Audio FX"


def test_search_plugins() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    eng.publish_plugin(dev.developer_id, "Alpha Tool", "desc", category="audio")
    eng.publish_plugin(dev.developer_id, "Beta Tool", "desc", category="analytics")
    results = eng.search_plugins(query="alpha")
    assert len(results) == 1
    audio_results = eng.search_plugins(category="audio")
    assert len(audio_results) == 1


def test_add_version() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d", version="1.0.0")
    ver = eng.add_version(must(plugin).plugin_id, "1.1.0", "Bug fixes")
    assert ver is not None
    assert ver.version == "1.1.0"
    p = eng.get_plugin(must(plugin).plugin_id)
    assert must(p)["current_version"] == "1.1.0"


def test_install_plugin() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    inst = eng.install_plugin(must(plugin).plugin_id, "u2")
    assert inst is not None
    assert inst.user_id == "u2"
    p = eng.get_plugin(must(plugin).plugin_id)
    assert must(p)["install_count"] == 1


def test_install_idempotent() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.install_plugin(must(plugin).plugin_id, "u2")
    result = eng.install_plugin(must(plugin).plugin_id, "u2")
    assert result is None


def test_uninstall_plugin() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.install_plugin(must(plugin).plugin_id, "u2")
    assert eng.uninstall_plugin(must(plugin).plugin_id, "u2") is True
    installs = eng.list_user_installs("u2")
    assert len(installs) == 0


def test_list_user_installs() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    p1 = eng.publish_plugin(dev.developer_id, "P1", "d1")
    p2 = eng.publish_plugin(dev.developer_id, "P2", "d2")
    eng.install_plugin(must(p1).plugin_id, "u2")
    eng.install_plugin(must(p2).plugin_id, "u2")
    installs = eng.list_user_installs("u2")
    assert len(installs) == 2


def test_add_review() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    review = eng.add_review(must(plugin).plugin_id, "u2", 4, "Good", "Works well")
    assert review is not None
    assert review.rating == 4
    p = eng.get_plugin(must(plugin).plugin_id)
    assert must(p)["avg_rating"] == 4.0


def test_review_clamps_rating() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    review = eng.add_review(must(plugin).plugin_id, "u2", 10)
    assert must(review).rating == 5


def test_list_reviews() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.add_review(must(plugin).plugin_id, "u2", 5)
    eng.add_review(must(plugin).plugin_id, "u3", 3)
    reviews = eng.list_reviews(must(plugin).plugin_id)
    assert len(reviews) == 2


def test_vote_helpful_dedups_per_voter() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    review = eng.add_review(must(plugin).plugin_id, "u2", 5)
    # First vote counts; the same voter's repeat is idempotent (False, no bump).
    assert eng.vote_helpful(must(review).review_id, "u3") is True
    assert eng.vote_helpful(must(review).review_id, "u3") is False
    assert must(review).helpful_votes == 1
    # A different voter still counts; an unknown review is None (not-found).
    assert eng.vote_helpful(must(review).review_id, "u4") is True
    assert must(review).helpful_votes == 2
    assert eng.vote_helpful("nonexistent", "u3") is None


def test_vote_helpful_voters_never_leak_into_review_payloads() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    review = eng.add_review(must(plugin).plugin_id, "u2", 5)
    eng.vote_helpful(must(review).review_id, "voter-secret")
    (listed,) = eng.list_reviews(must(plugin).plugin_id)
    # The voter registry lives outside the dataclass — asdict() payloads carry
    # only the count, never who voted.
    assert listed["helpful_votes"] == 1
    assert "voter-secret" not in repr(listed)


def test_create_collection() -> None:
    eng = PluginMarketplace()
    col = eng.create_collection("Best Audio", "Top audio plugins")
    assert col.collection_id
    result = eng.get_collection(col.collection_id)
    assert result is not None


def test_list_collections() -> None:
    eng = PluginMarketplace()
    eng.create_collection("A")
    eng.create_collection("B")
    assert len(eng.list_collections()) == 2


def test_developer_revenue_stats() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    eng.publish_plugin(dev.developer_id, "Paid Plugin", "d", pricing="one_time", price_cents=999)
    stats = eng.developer_revenue_stats(dev.developer_id)
    assert stats["total_plugins"] == 1
    assert stats["developer_id"] == dev.developer_id


def test_trending_plugins() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    p1 = eng.publish_plugin(dev.developer_id, "Popular", "d")
    eng.publish_plugin(dev.developer_id, "Niche", "d")
    for _ in range(5):
        eng.install_plugin(must(p1).plugin_id, f"user_{_}")
    trending = eng.trending_plugins(limit=5)
    assert len(trending) >= 1
    assert trending[0]["name"] == "Popular"


def test_list_developers() -> None:
    eng = PluginMarketplace()
    eng.register_developer("u1", "Dev One")
    eng.register_developer("u2", "Dev Two")
    assert len(eng.list_developers()) == 2


def test_add_version_plugin_not_found() -> None:
    eng = PluginMarketplace()
    assert eng.add_version("bad_plugin", "2.0.0") is None


def test_search_by_pricing() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    eng.publish_plugin(dev.developer_id, "Free One", "d", pricing="free")
    eng.publish_plugin(dev.developer_id, "Paid One", "d", pricing="one_time", price_cents=500)
    paid = eng.search_plugins(pricing="one_time")
    assert len(paid) == 1
    assert paid[0]["name"] == "Paid One"


def test_featured_plugins() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "Star", "d")
    must(plugin).featured = True
    featured = eng.featured_plugins()
    assert len(featured) == 1
    assert featured[0]["name"] == "Star"


def test_install_plugin_not_found() -> None:
    eng = PluginMarketplace()
    assert eng.install_plugin("bad_plugin", "u2") is None


def test_uninstall_not_installed() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    assert eng.uninstall_plugin(must(plugin).plugin_id, "never_installed") is False


def test_add_review_plugin_not_found() -> None:
    eng = PluginMarketplace()
    assert eng.add_review("bad_plugin", "u2", 5) is None


def test_recalc_rating_no_reviews_is_noop() -> None:
    eng = PluginMarketplace()
    eng._recalc_rating("ghost")  # no reviews, no plugin → early return
    assert eng.get_plugin("ghost") is None


def test_developer_revenue_stats_unknown() -> None:
    eng = PluginMarketplace()
    assert eng.developer_revenue_stats("unknown") == {}


def test_install_with_orphaned_developer_still_succeeds() -> None:
    """A real active install persists for the requested user even after the developer is removed."""
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    del eng._developers[dev.developer_id]  # orphan the plugin's developer
    installed = eng.install_plugin(must(plugin).plugin_id, "u2")
    assert installed is not None
    assert installed.plugin_id == must(plugin).plugin_id
    assert installed.user_id == "u2"
    assert installed.uninstalled_at is None
    stored = eng.list_user_installs("u2")
    assert len(stored) == 1
    assert stored[0]["install_id"] == installed.install_id
    assert stored[0]["plugin_id"] == must(plugin).plugin_id
    assert must(eng.get_plugin(must(plugin).plugin_id))["install_count"] == 1


def test_uninstall_skips_other_users_install() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.install_plugin(must(plugin).plugin_id, "owner")
    assert eng.uninstall_plugin(must(plugin).plugin_id, "someone_else") is False


def test_uninstall_after_plugin_removed() -> None:
    eng = PluginMarketplace()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.install_plugin(must(plugin).plugin_id, "u2")
    del eng._plugins[must(plugin).plugin_id]  # install record outlives the plugin
    assert eng.uninstall_plugin(must(plugin).plugin_id, "u2") is True
