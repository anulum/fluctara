# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ORM Presets
"""Tests for the ORM-backed preset manager.

Covers the built-in catalogue and built-in lookup, user preset creation,
lookup and deletion, the refusal to delete a built-in, the not-found delete,
the combined built-in plus user listing with category and user filters, the
unknown-preset return, and search. Each test runs against a fresh in-memory
SQLite database.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import Base
from fluctara.platform.orm_presets import ORMPresetLibrary
from fluctara.platform.presets import PresetCategory
from tests.orm_session_support import owned_session
from tests.unit._perf_budget import perf_budget


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _manager() -> ORMPresetLibrary:
    return ORMPresetLibrary(db=_db())


class TestORMPresetLibrary:
    def test_builtins_and_lookup(self) -> None:
        mgr = _manager()
        builtins = mgr.get_builtin()
        assert builtins
        first_id = next(iter(builtins))
        assert mgr.get_preset(first_id) is not None

    def test_create_lookup_delete_user_preset(self) -> None:
        mgr = _manager()
        # Unknown categories fail before persisting, leaving zero poisoned rows.
        with pytest.raises(ValueError):
            mgr.create_user_preset("Poison", 10.0, 200.0, 30, "u1", category="bogus")
        assert [p for p in mgr.list_all(user_id="u1") if p.created_by == "u1"] == []

        p = mgr.create_user_preset("My Preset", 10.0, 200.0, 30, "u1", category="custom")
        assert p.name == "My Preset"
        assert mgr.get_preset(p.preset_id) is not None
        assert mgr.delete_user_preset(p.preset_id) is True
        assert mgr.delete_user_preset(p.preset_id) is False

    def test_delete_builtin_refused(self) -> None:
        mgr = _manager()
        first_id = next(iter(mgr.get_builtin()))
        assert mgr.delete_user_preset(first_id) is False

    def test_get_preset_not_found(self) -> None:
        assert _manager().get_preset("bad") is None

    def test_ownership_scoping(self) -> None:
        mgr = _manager()
        p = mgr.create_user_preset("Owned", 10.0, 200.0, 30, "owner", category="custom")
        # The owner sees it; a non-owner is told not-found (no existence leak).
        assert mgr.get_preset(p.preset_id, user_id="owner") is not None
        assert mgr.get_preset(p.preset_id, user_id="intruder") is None
        # A non-owner cannot delete; the row survives; the owner can.
        assert mgr.delete_user_preset(p.preset_id, user_id="intruder") is False
        assert mgr.get_preset(p.preset_id, user_id="owner") is not None
        assert mgr.delete_user_preset(p.preset_id, user_id="owner") is True

    def test_builtin_lookup_ignores_user_scope(self) -> None:
        mgr = _manager()
        first_id = next(iter(mgr.get_builtin()))
        assert mgr.get_preset(first_id, user_id="anyone") is not None

    def test_list_all_with_filters(self) -> None:
        mgr = _manager()
        mgr.create_user_preset("Custom One", 10.0, 200.0, 30, "u1", category="custom")
        assert len(mgr.list_all()) >= 1
        custom = mgr.list_all(category=PresetCategory.CUSTOM)
        assert all(p.category == PresetCategory.CUSTOM for p in custom)
        user_only = mgr.list_all(user_id="u1")
        assert any(p.created_by == "u1" for p in user_only)

    def test_search(self) -> None:
        mgr = _manager()
        mgr.create_user_preset("Focus Boost", 10.0, 200.0, 30, "u1")
        results = mgr.search("focus")
        assert isinstance(results, list)

    def test_tags_and_frequencies_round_trip(self) -> None:
        # User tags and the beat frequency survive the create → persist → fetch
        # round-trip.
        mgr = _manager()
        p = mgr.create_user_preset(
            "Tagged", 12.0, 220.0, 20, "u1", category="focus", tags=["work", "concentration"]
        )
        assert p.beat_frequency == 12.0
        fetched = mgr.get_preset(p.preset_id)
        assert fetched is not None
        assert fetched.tags == ["work", "concentration"]

    def test_corrupt_params_json_falls_back_to_custom(self) -> None:
        # Rows with malformed JSON or legacy unknown category strings fall back
        # cleanly to PresetCategory.CUSTOM instead of crashing listing/reads.
        from fluctara.db.models import Preset as PresetModel

        db = _db()
        mgr = ORMPresetLibrary(db=db)
        row = PresetModel(
            user_id="u1", name="Broken", carrier_hz=200.0, beat_hz=10.0, params_json="{invalid"
        )
        legacy = PresetModel(
            user_id="u1",
            name="LegacyCat",
            carrier_hz=200.0,
            beat_hz=10.0,
            params_json='{"category": "bogus"}',
        )
        db.add_all([row, legacy])
        db.commit()
        db.refresh(row)
        db.refresh(legacy)
        preset = mgr.get_preset(row.id)
        assert preset is not None
        assert preset.category == PresetCategory.CUSTOM
        legacy_preset = mgr.get_preset(legacy.id)
        assert legacy_preset is not None
        assert legacy_preset.category == PresetCategory.CUSTOM
        custom = mgr.list_all(category=PresetCategory.CUSTOM)
        assert {row.id, legacy.id}.issubset({p.preset_id for p in custom})


class TestORMPresetPerformance:
    """Preset listing reads the built-in plus user catalogue on the picker path."""

    def test_list_budget(self) -> None:
        mgr = _manager()
        for i in range(100):
            mgr.create_user_preset(f"P{i}", 10.0, 200.0, 30, "u1")
        start = time.perf_counter()
        for _i in range(500):
            mgr.list_all(user_id="u1")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"orm presets too slow: {elapsed:.3f}s"
