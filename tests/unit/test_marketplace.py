# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.marketplace.engine import MarketplaceEngine


def test_register_developer():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev One")
    assert dev.developer_id
    assert dev.display_name == "Dev One"
    assert dev.revenue_share_pct == 70.0


def test_register_verified_developer():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Pro Dev", tier="verified")
    assert dev.verified is True
    assert dev.revenue_share_pct == 80.0


def test_get_developer():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    result = eng.get_developer(dev.developer_id)
    assert result is not None
    assert eng.get_developer("nonexistent") is None


def test_publish_plugin():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "My Plugin", "A great plugin", category="audio")
    assert plugin is not None
    assert plugin.status == "published"
    assert plugin.slug == "my-plugin"


def test_publish_requires_developer():
    eng = MarketplaceEngine()
    result = eng.publish_plugin("nonexistent", "Plugin", "desc")
    assert result is None


def test_slug_deduplication():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    p1 = eng.publish_plugin(dev.developer_id, "Test Plugin", "d1")
    p2 = eng.publish_plugin(dev.developer_id, "Test Plugin", "d2")
    assert p1.slug != p2.slug


def test_get_plugin_by_slug():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "Audio FX", "desc")
    result = eng.get_plugin_by_slug(plugin.slug)
    assert result is not None
    assert result["name"] == "Audio FX"


def test_search_plugins():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    eng.publish_plugin(dev.developer_id, "Alpha Tool", "desc", category="audio")
    eng.publish_plugin(dev.developer_id, "Beta Tool", "desc", category="analytics")
    results = eng.search_plugins(query="alpha")
    assert len(results) == 1
    audio_results = eng.search_plugins(category="audio")
    assert len(audio_results) == 1


def test_add_version():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d", version="1.0.0")
    ver = eng.add_version(plugin.plugin_id, "1.1.0", "Bug fixes")
    assert ver is not None
    assert ver.version == "1.1.0"
    p = eng.get_plugin(plugin.plugin_id)
    assert p["current_version"] == "1.1.0"


def test_install_plugin():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    inst = eng.install_plugin(plugin.plugin_id, "u2")
    assert inst is not None
    assert inst.user_id == "u2"
    p = eng.get_plugin(plugin.plugin_id)
    assert p["install_count"] == 1


def test_install_idempotent():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.install_plugin(plugin.plugin_id, "u2")
    result = eng.install_plugin(plugin.plugin_id, "u2")
    assert result is None


def test_uninstall_plugin():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.install_plugin(plugin.plugin_id, "u2")
    assert eng.uninstall_plugin(plugin.plugin_id, "u2") is True
    installs = eng.list_user_installs("u2")
    assert len(installs) == 0


def test_list_user_installs():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    p1 = eng.publish_plugin(dev.developer_id, "P1", "d1")
    p2 = eng.publish_plugin(dev.developer_id, "P2", "d2")
    eng.install_plugin(p1.plugin_id, "u2")
    eng.install_plugin(p2.plugin_id, "u2")
    installs = eng.list_user_installs("u2")
    assert len(installs) == 2


def test_add_review():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    review = eng.add_review(plugin.plugin_id, "u2", 4, "Good", "Works well")
    assert review is not None
    assert review.rating == 4
    p = eng.get_plugin(plugin.plugin_id)
    assert p["avg_rating"] == 4.0


def test_review_clamps_rating():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    review = eng.add_review(plugin.plugin_id, "u2", 10)
    assert review.rating == 5


def test_list_reviews():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    eng.add_review(plugin.plugin_id, "u2", 5)
    eng.add_review(plugin.plugin_id, "u3", 3)
    reviews = eng.list_reviews(plugin.plugin_id)
    assert len(reviews) == 2


def test_vote_helpful():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    plugin = eng.publish_plugin(dev.developer_id, "P", "d")
    review = eng.add_review(plugin.plugin_id, "u2", 5)
    assert eng.vote_helpful(review.review_id) is True
    assert eng.vote_helpful("nonexistent") is False


def test_create_collection():
    eng = MarketplaceEngine()
    col = eng.create_collection("Best Audio", "Top audio plugins")
    assert col.collection_id
    result = eng.get_collection(col.collection_id)
    assert result is not None


def test_list_collections():
    eng = MarketplaceEngine()
    eng.create_collection("A")
    eng.create_collection("B")
    assert len(eng.list_collections()) == 2


def test_developer_revenue_stats():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    eng.publish_plugin(dev.developer_id, "Paid Plugin", "d", pricing="one_time", price_cents=999)
    stats = eng.developer_revenue_stats(dev.developer_id)
    assert stats["total_plugins"] == 1
    assert stats["developer_id"] == dev.developer_id


def test_trending_plugins():
    eng = MarketplaceEngine()
    dev = eng.register_developer("u1", "Dev")
    p1 = eng.publish_plugin(dev.developer_id, "Popular", "d")
    eng.publish_plugin(dev.developer_id, "Niche", "d")
    for _ in range(5):
        eng.install_plugin(p1.plugin_id, f"user_{_}")
    trending = eng.trending_plugins(limit=5)
    assert len(trending) >= 1
    assert trending[0]["name"] == "Popular"
