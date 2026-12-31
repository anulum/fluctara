# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared catalogue and accessibility retention
"""Check account ownership without adding identifiers to shared response bodies."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from fluctara.api.v1 import i18ncompat, marketplacecompat
from tests.integration.retention_accounts import LARGE, Account, accounts

_I18N = "/api/v3/i18n"
_ACCESS = f"{_I18N}/accessibility"
_MARKET = "/api/v3/marketplace"
_DEVS = f"{_MARKET}/developers"
_PLUGINS = f"{_MARKET}/plugins"
_COLLECTIONS = f"{_MARKET}/collections"


def _publish(writer: Account, developer: str) -> str:
    """Publish a uniquely named plugin through the compatibility catalogue."""
    record = {"name": "Sound", "developer_id": developer, "slug": uuid4().hex, "category": "audio"}
    return str(writer.post(_PLUGINS, record)["id"])


def test_shared_translations_and_aria_follow_the_last_writer(client: TestClient) -> None:
    """Replacing a shared key transfers the entry, including its erasure responsibility."""
    translations = f"{_I18N}/translations"
    aria = f"{_ACCESS}/aria"
    key = uuid4().hex
    common = {"language": "en", "key": key}
    element = {"element_id": key, "role": "button"}
    with accounts(client) as (alice, bob):
        alice.post(translations, {**common, "value": "Start"})
        alice.post(aria, {**element, "label": "Start"})
        bob.post(translations, {**common, "value": "Begin"})
        bob.post(aria, {**element, "label": "Begin"})
        alice.post(
            translations, {**common, "value": "Play", "plural_forms": {"one": LARGE}}, status=422
        )
        alice.post(aria, {**element, "label": LARGE}, status=422)
        for n in range(17):
            alice.post(translations, {"language": "en", "key": f"{key}-{n}", "value": str(n)})
            alice.post(aria, {"element_id": f"{key}-{n}", "role": "button"})
        visible = bob.get(f"{translations}/en")["translations"]
        assert f"{key}-0" not in visible
        assert visible[f"{key}-1"] == "1"
        bob.get(f"{aria}/{key}-0", status=404)
        assert i18ncompat.erase_user_data(alice.user_id) == 32
        assert bob.get(f"{translations}/en")["translations"][key] == "Begin"
        config = bob.get(f"{aria}/{key}")
        assert config["config"]["label"] == "Begin"
        assert bob.user_id not in str(config)
        assert i18ncompat.erase_user_data(bob.user_id) == 2
        assert key not in alice.get(f"{translations}/en")["translations"]
        alice.get(f"{aria}/{key}", status=404)


def test_shortcut_updates_restore_only_fields_last_written_by_the_account(
    client: TestClient,
) -> None:
    """Revert one contributor to the keyboard defaults without undoing a peer's edit."""
    shortcuts = f"{_ACCESS}/shortcuts"
    update = f"{shortcuts}/open-search"
    with accounts(client) as (alice, bob):
        alice.request("PATCH", update, {"key": "R", "modifiers": ["Shift"]})
        bob.request("PATCH", update, {"modifiers": ["Alt"]})
        bob.request("PATCH", update, {"key": LARGE, "enabled": False}, status=422)
        current = next(s for s in bob.get(shortcuts)["shortcuts"] if s["id"] == "open-search")
        assert current["key_combo"] == "Alt+R"
        assert current["enabled"]
        assert i18ncompat.erase_user_data(alice.user_id) == 1
        remaining = next(s for s in bob.get(shortcuts)["shortcuts"] if s["id"] == "open-search")
        assert remaining["key_combo"] == "Alt+K"


def test_profile_retirement_detaches_a_preference_and_invalid_edits_are_atomic(
    client: TestClient,
) -> None:
    """An active preference cannot follow its expired local profile."""
    profiles = f"{_ACCESS}/profiles"
    prefs = f"{_I18N}/preferences"
    with accounts(client) as (alice, bob):
        peer = bob.post(profiles, {"name": "Personal"})["id"]
        ids = [alice.post(profiles, {"name": str(n)})["id"] for n in range(16)]
        alice.post(prefs, {"language": "en", "accessibility_profile_id": ids[1]})
        alice.post(prefs, {"language": "en", "timezone": LARGE}, status=422)
        alice.request("PATCH", f"{profiles}/{ids[0]}", {"name": "Latest"})
        old = f"{profiles}/{ids[1]}"
        alice.request("PATCH", old, {"name": "Partial", "custom_css": LARGE}, status=422)
        assert alice.get(old)["name"] == "1"
        assert alice.get(f"{prefs}/{alice.user_id}")["accessibility_profile_id"] == ids[1]
        alice.post(profiles, {"name": "One more"})
        alice.get(old, status=404)
        assert alice.get(f"{prefs}/{alice.user_id}")["accessibility_profile_id"] is None
        assert alice.get(f"{profiles}/{ids[0]}")["name"] == "Latest"
        alice.post(prefs, {"language": "en", "accessibility_profile_id": ids[0]})
        alice.post(profiles, {"name": "Extra"})
        alice.get(f"{profiles}/{ids[2]}", status=404)
        assert alice.get(f"{prefs}/{alice.user_id}")["accessibility_profile_id"] == ids[0]
        assert bob.get(f"{profiles}/{peer}")["name"] == "Personal"


def test_plugin_versions_and_metadata_validate_the_merged_record(client: TestClient) -> None:
    """The current version always names the last retained release."""
    with accounts(client) as (alice, _):
        dev = alice.post(_DEVS, {"display_name": "Composer"})["id"]
        pid = _publish(alice, dev)
        path = f"{_PLUGINS}/{pid}"
        for n in range(17):
            alice.post(f"{path}/versions", {"version": str(n)})
        before = alice.get(path)
        assert before["current_version"] == "16"
        assert [v["version"] for v in before["versions"]] == [str(n) for n in range(1, 17)]
        alice.post(f"{path}/versions", {"version": "17", "changelog": "x" * 64_800}, status=422)
        alice.request("PUT", path, {"description": "x" * 64_800, "featured": True}, status=422)
        assert alice.get(path) == before


def test_expiring_a_plugin_releases_its_slug_reviews_installs_and_collection_links(
    client: TestClient,
) -> None:
    """All linked views reflect the retained listings and permit reuse of a retired slug."""
    with accounts(client) as (alice, bob):
        dev = alice.post(_DEVS, {"display_name": "Maker"})["id"]
        oldest = _publish(alice, dev)
        path = f"{_PLUGINS}/{oldest}"
        slug = bob.get(path)["slug"]
        other = _publish(alice, dev)
        bob.post(f"{path}/install")
        bob.post(f"{path}/reviews", {"rating": 4})
        col = bob.post(_COLLECTIONS, {"name": "List", "plugin_ids": [other, oldest, "external"]})
        assert bob.user_id not in str(col)
        later = bob.post(_COLLECTIONS, {"name": "Separate"})
        bob.post(f"{_COLLECTIONS}/{later['id']}/plugins", {"plugin_id": oldest})
        for _ in range(14):
            _publish(alice, dev)
        invalid = {
            "name": "Long",
            "developer_id": dev,
            "category": "audio",
            "slug": uuid4().hex,
            "tags": [LARGE],
        }
        alice.post(_PLUGINS, invalid, status=422)
        assert len(bob.get(f"{path}/reviews")["reviews"]) == 1
        _publish(alice, dev)
        bob.get(path, status=404)
        bob.get(f"{_PLUGINS}/slug/{slug}", status=404)
        assert bob.get(f"{path}/reviews")["reviews"] == []
        assert bob.get(f"{_MARKET}/users/{bob.user_id}/installs")["installs"] == []
        assert bob.get(f"{_COLLECTIONS}/{col['id']}")["plugin_ids"] == [other, "external"]
        assert bob.get(f"{_COLLECTIONS}/{later['id']}")["plugin_ids"] == []
        developer = bob.get(f"{_DEVS}/{dev}")
        assert developer["plugins_published"] == 16
        assert developer["total_installs"] == 0
        reused = alice.post(_PLUGINS, {**invalid, "tags": [], "slug": slug})
        assert reused["id"] != oldest


def test_developer_and_collection_retirement_is_private_to_the_creator(client: TestClient) -> None:
    """Retirement follows the creator rather than the user-supplied curator label."""
    with accounts(client) as (alice, bob):
        dev = alice.post(_DEVS, {"display_name": "First"})["id"]
        second = alice.post(_DEVS, {"display_name": "Second"})["id"]
        first_id = _publish(alice, dev)
        other = _publish(alice, second)
        peer = bob.post(_COLLECTIONS, {"name": "Peer"})
        paths = [
            alice.post(_COLLECTIONS, {"name": str(n), "curated_by": "Peer"})["id"]
            for n in range(16)
        ]
        bob.post(f"{_COLLECTIONS}/{paths[0]}/plugins", {"plugin_id": other})
        alice.post(_COLLECTIONS, {"name": "Large", "description": LARGE}, status=422)
        assert alice.get(f"{_COLLECTIONS}/{paths[0]}")["plugin_ids"] == [other]
        alice.post(_COLLECTIONS, {"name": "Newest"})
        bob.get(f"{_COLLECTIONS}/{paths[0]}", status=404)
        for _ in range(15):
            alice.post(_DEVS, {"display_name": "Studio"})
        alice.get(f"{_DEVS}/{dev}", status=404)
        alice.get(f"{_PLUGINS}/{first_id}", status=404)
        assert alice.get(f"{_PLUGINS}/{other}")["developer_id"] == second
        assert bob.get(f"{_COLLECTIONS}/{peer['id']}")["name"] == "Peer"


def test_install_review_and_contribution_windows_span_developers(client: TestClient) -> None:
    """A writer can reach more than one creator. Totals lose only the expired entries."""
    with accounts(client) as (alice, bob), accounts(client) as (carol, _):
        dev = alice.post(_DEVS, {"display_name": "Composer"})["id"]
        other = bob.post(_DEVS, {"display_name": "Producer"})["id"]
        peer = _publish(bob, other)
        ids = [_publish(alice, dev) for _ in range(16)]
        bob.post(f"{_PLUGINS}/{peer}/install")
        bob.post(f"{_PLUGINS}/{peer}/reviews", {"rating": 3})
        col = bob.post(_COLLECTIONS, {"name": "Shared"})["id"]
        for pid in [peer, *ids]:
            path = f"{_PLUGINS}/{pid}"
            carol.post(f"{path}/install")
            carol.post(f"{path}/reviews", {"rating": 5})
            carol.post(f"{_COLLECTIONS}/{col}/plugins", {"plugin_id": pid})
        retained = bob.get(f"{_PLUGINS}/{peer}")
        assert retained["rating_count"] == retained["install_count"] == 1
        assert retained["avg_rating"] == 3
        assert bob.get(f"{_DEVS}/{other}")["total_installs"] == 1
        assert bob.get(f"{_COLLECTIONS}/{col}")["plugin_ids"] == ids
        bob.post(f"{_PLUGINS}/{ids[0]}/reviews", {"rating": 1, "body": LARGE}, status=422)
        assert alice.get(f"{_PLUGINS}/{ids[0]}")["rating_count"] == 1
        assert marketplacecompat.erase_user_data(carol.user_id) == 48
        assert bob.get(f"{_COLLECTIONS}/{col}")["plugin_ids"] == []
        assert bob.get(f"{_DEVS}/{dev}")["total_installs"] == 0
        assert bob.get(f"{_PLUGINS}/{ids[0]}")["rating_count"] == 0
