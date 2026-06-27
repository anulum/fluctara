# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test mail preferences
"""Tests for persistent mail preferences and optional-mail consent decisions."""

from __future__ import annotations

from pathlib import Path

from fluctara.mail.preferences import MailPreferenceService, MailPreferenceUpdate
from fluctara.mail.sqlite_store import SQLiteMailStore


def test_preference_service_persists_optional_consent_without_disabling_required_mail(
    tmp_path: Path,
) -> None:
    """Preference updates write real SQLite preferences and consent rows."""
    store = SQLiteMailStore(str(tmp_path / "mail.db"))
    service = MailPreferenceService(store)

    initial = service.get_preferences(user_id="user-1", email="User@Example.Test")

    assert initial["security_enabled"] is True
    assert initial["account_enabled"] is True
    assert initial["billing_enabled"] is True
    assert initial["product_notice_enabled"] is True
    assert initial["digest_enabled"] is False
    assert initial["research_enabled"] is False
    assert initial["marketing_enabled"] is False
    assert initial["preferred_locale"] == "en"
    assert initial["consents"] == {
        "digest": False,
        "research": False,
        "marketing": False,
    }

    updated = service.update_preferences(
        user_id="user-1",
        email="User@Example.Test",
        update=MailPreferenceUpdate(
            digest_enabled=True,
            marketing_enabled=True,
            preferred_locale="sk",
        ),
    )

    assert updated["security_enabled"] is True
    assert updated["account_enabled"] is True
    assert updated["billing_enabled"] is True
    assert updated["product_notice_enabled"] is True
    assert updated["digest_enabled"] is True
    assert updated["research_enabled"] is False
    assert updated["marketing_enabled"] is True
    assert updated["preferred_locale"] == "sk"
    assert updated["consents"] == {
        "digest": True,
        "research": False,
        "marketing": True,
    }
    assert store.has_consent(user_id="user-1", email="user@example.test", purpose="digest")
    assert store.has_consent(user_id="user-1", email="user@example.test", purpose="marketing")

    revoked = service.update_preferences(
        user_id="user-1",
        email="User@Example.Test",
        update=MailPreferenceUpdate(marketing_enabled=False),
    )

    assert revoked["security_enabled"] is True
    assert revoked["marketing_enabled"] is False
    assert revoked["digest_enabled"] is True
    assert revoked["consents"] == {
        "digest": True,
        "research": False,
        "marketing": False,
    }
    assert not store.has_consent(
        user_id="user-1",
        email="user@example.test",
        purpose="marketing",
    )

    research = service.update_preferences(
        user_id="user-1",
        email="User@Example.Test",
        update=MailPreferenceUpdate(research_enabled=True),
    )

    assert research["research_enabled"] is True
    assert research["consents"] == {
        "digest": True,
        "research": True,
        "marketing": False,
    }

    unchanged = service.update_preferences(
        user_id="user-1",
        email="User@Example.Test",
        update=MailPreferenceUpdate(),
    )

    assert unchanged["research_enabled"] is True
    assert unchanged["digest_enabled"] is True
    assert unchanged["marketing_enabled"] is False

    store.upsert_preferences("user-1", {"unknown_flag": True})
    assert store.get_preferences("user-1")["research_enabled"] is True
    store.close()
