# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — i18n Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/i18n`` surface.

The point of Tier 4.1 wiring: translations, accessibility profiles and WCAG
audit results written through the HTTP routes must land in the ORM
``GenericStore`` (engine ``"i18n"``) and be served back by a *different*
``I18nAccessibilitySuite`` instance on a *different* session bound to the same
database — the situation after a process restart. The former module-global
in-memory suite lost everything. Also pins that a profile is owner-scoped by its
user-keyed entity and that a per-locale translation map round-trips.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.i18n.suite import I18nAccessibilitySuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/i18n"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_translation_is_served_by_a_fresh_suite(self) -> None:
        editor = _as("editor")
        editor.post(
            f"{_BASE}/translations",
            json={"key": "greeting", "locale": "sk", "value": "Ahoj", "context": "home"},
        )

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            got = I18nAccessibilitySuite(db=fresh_db).get_translation("greeting", "sk")
        assert got["value"] == "Ahoj"
        assert got.get("_missing") is None

    def test_per_locale_map_and_coverage_round_trip(self) -> None:
        editor = _as("editor")
        editor.post(f"{_BASE}/translations", json={"key": "a", "locale": "en", "value": "A"})
        editor.post(f"{_BASE}/translations", json={"key": "b", "locale": "en", "value": "B"})
        editor.post(f"{_BASE}/translations", json={"key": "a", "locale": "sk", "value": "Á"})

        with _TestSession() as fresh_db:
            suite = I18nAccessibilitySuite(db=fresh_db)
            keys = {t["key"] for t in suite.list_translations("en")}
            coverage = suite.get_translation_coverage("sk")
        assert keys == {"a", "b"}
        assert coverage["total_keys"] == 2
        assert coverage["translated"] == 1
        assert coverage["missing_keys"] == ["b"]

    def test_profile_persists_and_is_owner_keyed(self) -> None:
        alice = _as("alice-i18n")
        created = alice.post(
            f"{_BASE}/profiles",
            json={"settings": {"high_contrast": True, "font_scale": 1.5}},
        )
        assert created.status_code == 200
        assert created.json()["high_contrast"] is True

        with _TestSession() as fresh_db:
            revived = I18nAccessibilitySuite(db=fresh_db).get_profile("alice-i18n")
        assert revived is not None
        assert revived["high_contrast"] is True
        assert revived["font_scale"] == 1.5

        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "i18n",
                    GenericStore.entity_type == "profile",
                    GenericStore.entity_id == "alice-i18n",
                )
                .one()
            )
            assert row.user_id == "alice-i18n"

    def test_profile_update_merges_across_instances(self) -> None:
        alice = _as("alice-i18n")
        alice.post(f"{_BASE}/profiles", json={"settings": {"high_contrast": True}})
        alice.post(f"{_BASE}/profiles", json={"settings": {"reduced_motion": True}})

        with _TestSession() as fresh_db:
            revived = I18nAccessibilitySuite(db=fresh_db).get_profile("alice-i18n")
        assert revived is not None
        # The second update merged onto the first — both flags persist.
        assert revived["high_contrast"] is True
        assert revived["reduced_motion"] is True

    def test_audits_accumulate_across_instances(self) -> None:
        auditor = _as("auditor")
        auditor.post(f"{_BASE}/audit", json={"target_level": "AA"})
        auditor.post(f"{_BASE}/audit", json={"target_level": "AAA"})

        with _TestSession() as fresh_db:
            audits = I18nAccessibilitySuite(db=fresh_db).list_audits()
        assert len(audits) == 2
        # Append order survives: the AA audit was recorded first.
        assert audits[0]["target_level"] == "AA"
        assert audits[1]["target_level"] == "AAA"
