# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Marketplace Developer Terms
"""Developer verification and revenue share are granted by an operator, never requested.

Covers the terms module itself, the in-memory :class:`PluginMarketplace` and the
persistent :class:`ORMPluginStore`: a publisher asking for a tier starts unverified at
the base share, an operator grant sets both and is audited, an unknown tier is
refused, and rows written before the rule keep their tier and are listed for
operator review instead of being downgraded.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.db.models import Base
from fluctara.marketplace.developer_terms import (
    BASE_TIER,
    TIER_REVENUE_SHARE_PCT,
    UnknownDeveloperTierError,
    grant_terms,
    needs_operator_review,
    requested_terms,
    require_known_tier,
)
from fluctara.marketplace.orm_store import ORMPluginStore
from fluctara.marketplace.plugins import PluginMarketplace
from tests.orm_session_support import owned_session
from tests.unit._optional import must


def _session() -> Session:
    """A fresh in-memory SQLite session with the schema created."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _recent(stamp: str) -> bool:
    """Whether an ISO timestamp lies within the last five minutes."""
    return datetime.now(UTC) - datetime.fromisoformat(stamp) < timedelta(minutes=5)


class TestTerms:
    """The terms module: base terms, grants, audit entries and the review predicate."""

    def test_the_tiers_and_shares(self) -> None:
        """The base tier and the share of each grantable tier."""
        assert BASE_TIER == "free"
        assert TIER_REVENUE_SHARE_PCT == {"free": 70.0, "verified": 80.0, "premium": 85.0}

    @pytest.mark.parametrize("tier", ["free", "verified", "premium"])
    def test_a_request_starts_unverified_at_the_base_share(self, tier: str) -> None:
        """Whatever tier is asked for, the account starts unverified at the base share."""
        assert requested_terms(tier) == {
            "tier": "free",
            "verified": False,
            "revenue_share_pct": 70.0,
            "requested_tier": tier,
            "tier_grants": [],
        }

    def test_an_unknown_tier_is_refused(self) -> None:
        """An unknown tier is refused on request and on grant."""
        with pytest.raises(UnknownDeveloperTierError, match="'pro'.*free, premium, verified"):
            requested_terms("pro")
        with pytest.raises(UnknownDeveloperTierError):
            grant_terms({}, "platinum", "operator-1")
        assert require_known_tier("premium") == "premium"

    def test_a_grant_sets_the_terms_and_is_audited(self) -> None:
        """A grant sets the tier, mark and share and appends one audit entry."""
        record = requested_terms("premium")
        returned = grant_terms(record, "premium", "operator-1")
        assert returned is record
        assert (record["tier"], record["verified"], record["revenue_share_pct"]) == (
            "premium",
            True,
            85.0,
        )
        (entry,) = record["tier_grants"]
        assert _recent(entry.pop("granted_at"))
        assert entry == {
            "tier": "premium",
            "verified": True,
            "revenue_share_pct": 85.0,
            "previous_tier": "free",
            "granted_by": "operator-1",
        }

    def test_grants_accumulate_oldest_first(self) -> None:
        """Successive grants are kept oldest first with their previous tiers."""
        record = requested_terms("premium")
        grant_terms(record, "premium", "operator-1")
        grant_terms(record, "free", "operator-2")
        assert (record["tier"], record["verified"], record["revenue_share_pct"]) == (
            "free",
            False,
            70.0,
        )
        assert [
            (g["previous_tier"], g["tier"], g["granted_by"]) for g in record["tier_grants"]
        ] == [
            ("free", "premium", "operator-1"),
            ("premium", "free", "operator-2"),
        ]

    def test_a_grant_without_an_operator_id_is_refused(self) -> None:
        """A grant without a usable operator id is refused and changes nothing."""
        record = requested_terms("verified")
        for blank in ("", "   "):
            with pytest.raises(ValueError, match="operator"):
                grant_terms(record, "verified", blank)
        assert record == requested_terms("verified")

    def test_a_grant_on_a_record_without_terms_records_the_base_as_previous(self) -> None:
        """A record without terms reports the base tier as the previous one."""
        record: dict[str, object] = {"developer_id": "d1"}
        grant_terms(record, "verified", "operator-1")
        assert record["tier"] == "verified"
        grants = record["tier_grants"]
        assert isinstance(grants, list)
        assert grants[0]["previous_tier"] == "free"

    def test_which_records_await_an_operator(self) -> None:
        """Pending requests and legacy tiers await review until a grant decides them."""
        assert needs_operator_review(requested_terms("premium")) is True
        assert needs_operator_review(requested_terms("free")) is False
        # Rows written before the rule carry the asked-for tier and no request field.
        assert needs_operator_review({"tier": "premium"}) is True
        assert needs_operator_review({"tier": "free"}) is False
        assert needs_operator_review({}) is False
        decided = grant_terms(requested_terms("premium"), "free", "operator-1")
        assert needs_operator_review(decided) is False


class TestInMemoryMarketplace:
    """The rule through the in-memory PluginMarketplace."""

    def test_a_publisher_asking_for_premium_gets_unverified_and_the_base_share(self) -> None:
        """A publisher asking for premium is unverified at the base share."""
        eng = PluginMarketplace()
        dev = eng.register_developer("u1", "Dev", tier="premium")
        assert (dev.tier, dev.verified, dev.revenue_share_pct) == ("free", False, 70.0)
        assert dev.requested_tier == "premium"
        assert dev.tier_grants == []
        assert must(eng.developer_revenue_stats(dev.developer_id))["revenue_share_pct"] == 70.0

    def test_an_operator_grant_changes_both_and_is_audited(self) -> None:
        """An operator grant sets the mark and the share and is audited."""
        eng = PluginMarketplace()
        dev = eng.register_developer("u1", "Dev", tier="premium")
        assert [d["developer_id"] for d in eng.developers_pending_review()] == [dev.developer_id]
        granted = must(eng.grant_developer_tier(dev.developer_id, "premium", "operator-1"))
        assert granted is dev
        assert (dev.tier, dev.verified, dev.revenue_share_pct) == ("premium", True, 85.0)
        assert [(g["granted_by"], g["previous_tier"]) for g in dev.tier_grants] == [
            ("operator-1", "free")
        ]
        assert eng.developers_pending_review() == []
        stats = eng.developer_revenue_stats(dev.developer_id)
        assert (stats["tier"], stats["revenue_share_pct"]) == ("premium", 85.0)

    def test_an_unknown_developer_or_tier(self) -> None:
        """An unknown developer returns None and an unknown tier is refused."""
        eng = PluginMarketplace()
        assert eng.grant_developer_tier("missing", "premium", "operator-1") is None
        dev = eng.register_developer("u1", "Dev")
        with pytest.raises(UnknownDeveloperTierError):
            eng.grant_developer_tier(dev.developer_id, "platinum", "operator-1")
        with pytest.raises(UnknownDeveloperTierError):
            eng.register_developer("u2", "Dev", tier="platinum")
        assert (dev.tier, dev.tier_grants) == ("free", [])


class TestPersistentStore:
    """The rule through the persistent ORMPluginStore, legacy rows included."""

    def test_a_publisher_asking_for_premium_gets_unverified_and_the_base_share(self) -> None:
        """A publisher asking for premium is unverified at the base share."""
        eng = ORMPluginStore(db=_session())
        dev = eng.register_developer("u1", "Dev", tier="premium")
        stored = must(eng.get_developer(dev["developer_id"]))
        assert (stored["tier"], stored["verified"], stored["revenue_share_pct"]) == (
            "free",
            False,
            70.0,
        )
        assert stored["requested_tier"] == "premium"
        with pytest.raises(UnknownDeveloperTierError):
            eng.register_developer("u2", "Dev", tier="pro")
        assert len(eng.list_developers()) == 1

    def test_an_operator_grant_changes_both_is_audited_and_persists(self) -> None:
        """An operator grant is audited and read back through a new store."""
        db = _session()
        eng = ORMPluginStore(db=db)
        did = eng.register_developer("u1", "Dev", tier="verified")["developer_id"]
        assert [d["developer_id"] for d in eng.developers_pending_review()] == [did]
        granted = must(eng.grant_developer_tier(did, "verified", "operator-1"))
        assert (granted["tier"], granted["verified"], granted["revenue_share_pct"]) == (
            "verified",
            True,
            80.0,
        )
        reread = must(ORMPluginStore(db=db).get_developer(did))
        (entry,) = reread["tier_grants"]
        assert (entry["granted_by"], entry["previous_tier"], entry["tier"]) == (
            "operator-1",
            "free",
            "verified",
        )
        assert _recent(entry["granted_at"])
        assert eng.developers_pending_review() == []
        stats = must(eng.developer_revenue_stats(did))
        assert (stats["tier"], stats["revenue_share_pct"]) == ("verified", 80.0)

    def test_an_unknown_developer_or_tier(self) -> None:
        """An unknown developer returns None and an unknown tier is refused."""
        eng = ORMPluginStore(db=_session())
        assert eng.grant_developer_tier("missing", "premium", "operator-1") is None
        did = eng.register_developer("u1", "Dev")["developer_id"]
        with pytest.raises(UnknownDeveloperTierError):
            eng.grant_developer_tier(did, "platinum", "operator-1")
        assert must(eng.get_developer(did))["tier_grants"] == []

    def test_a_row_written_before_the_rule_keeps_its_tier_and_awaits_review(self) -> None:
        """A legacy row keeps its tier, is listed for review, and a grant records it."""
        eng = ORMPluginStore(db=_session())
        legacy = {
            "developer_id": "legacy0001",
            "user_id": "u-old",
            "display_name": "Old Dev",
            "tier": "premium",
            "plugin_count": 2,
            "total_revenue": 0,
            "created_at": "2026-11-01T00:00:00+00:00",
        }
        eng._store("developer", "legacy0001", legacy, user_id="u-old")
        eng.register_developer("u-new", "New Dev")

        # No silent downgrade: the tier stays, and the row is listed for an operator.
        assert must(eng.get_developer("legacy0001"))["tier"] == "premium"
        assert [d["developer_id"] for d in eng.developers_pending_review()] == ["legacy0001"]
        stats = must(eng.developer_revenue_stats("legacy0001"))
        assert (stats["tier"], stats["revenue_share_pct"]) == ("premium", None)

        granted = must(eng.grant_developer_tier("legacy0001", "verified", "operator-1"))
        assert (granted["tier"], granted["verified"], granted["revenue_share_pct"]) == (
            "verified",
            True,
            80.0,
        )
        assert granted["tier_grants"][0]["previous_tier"] == "premium"
        assert granted["plugin_count"] == 2
        assert eng.developers_pending_review() == []
