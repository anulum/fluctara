# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Membership
"""Tests for membership tiers and feature gating.

Covers tier ordering and access checks, feature gates including the
ungated-feature pass, the paths of the paid routes with the
unmatched-path default, per-tier limits, the frontend gate map, the tier
info table, and tier parsing across valid, lower-case and invalid inputs.
The module is pure logic with no Rust path.
"""

from __future__ import annotations

import pytest

from fluctara.platform.membership import (
    FEATURE_GATES,
    PLAN_FEATURES,
    Tier,
    can_access,
    check_feature,
    get_frontend_gates,
    get_limits,
    get_tier_info,
    parse_tier,
)
from fluctara.platform.paid_routes import check_api_path


class TestAccess:
    def test_can_access_ordering(self) -> None:
        assert can_access(Tier.PRO, Tier.PREMIUM) is True
        assert can_access(Tier.FREE, Tier.PREMIUM) is False
        assert can_access(Tier.PREMIUM, Tier.PREMIUM) is True


class TestFeatureGates:
    def test_free_feature(self) -> None:
        assert check_feature(Tier.FREE, "tab:frequencies") is True

    def test_premium_feature_gated(self) -> None:
        assert check_feature(Tier.FREE, "tab:cymatics") is False
        assert check_feature(Tier.PREMIUM, "tab:cymatics") is True

    def test_pro_feature_gated(self) -> None:
        assert check_feature(Tier.PREMIUM, "research_export") is False
        assert check_feature(Tier.PRO, "research_export") is True

    def test_only_published_items_are_offered(self) -> None:
        """Every plan item is a finished feature; Enterprise is agreed, not listed."""
        assert FEATURE_GATES == {
            "tab:frequencies": Tier.FREE,
            "tab:modulation": Tier.FREE,
            "tab:safety": Tier.FREE,
            "tab:evs": Tier.FREE,
            "device_integration": Tier.PREMIUM,
            "tab:analytics": Tier.PREMIUM,
            "tab:biofeedback": Tier.PREMIUM,
            "tab:cymatics": Tier.PREMIUM,
            "scpn_live_bridge": Tier.PRO,
            "tab:ssgf": Tier.PRO,
            "research_export": Tier.PRO,
        }

    def test_unknown_feature_is_open(self) -> None:
        assert check_feature(Tier.FREE, "no_such_feature") is True


class TestPaidPaths:
    """Compare concrete paths with the table of paid routes."""

    def test_a_paid_path_needs_the_plan_of_its_feature(self) -> None:
        """Premium and Pro routes refuse the tier below and admit their own."""
        assert check_api_path(Tier.FREE, "/api/v1/cymatics/chladni") is False
        assert check_api_path(Tier.PREMIUM, "/api/v1/cymatics/chladni") is True
        assert check_api_path(Tier.PREMIUM, "/api/v3/scpn/state") is False
        assert check_api_path(Tier.PRO, "/api/v3/scpn/state") is True

    def test_a_named_method_is_compared_alone(self) -> None:
        """Saving a workspace is paid; reading or deleting the saved one is not."""
        path = "/api/v1/ssgf/workspace"
        assert check_api_path(Tier.FREE, path) is False
        assert check_api_path(Tier.FREE, path, "PUT") is False
        assert check_api_path(Tier.FREE, path, "GET") is True
        assert check_api_path(Tier.FREE, path, "DELETE") is True

    def test_every_other_path_is_open(self) -> None:
        """A path outside the table, also one below a paid route, has no plan."""
        for path in ("/unknown/path", "/api/v1/data", "/api/v3/scpn/state/more"):
            assert check_api_path(Tier.FREE, path) is True


class TestTierInfo:
    @pytest.mark.parametrize(
        ("tier", "sessions", "minutes", "devices", "history"),
        [
            (Tier.FREE, 3, 20, 0, 7),
            (Tier.PREMIUM, None, 60, 3, 90),
            (Tier.PRO, None, 120, None, None),
        ],
    )
    def test_approved_personal_plan_limits(
        self,
        tier: Tier,
        sessions: int | None,
        minutes: int,
        devices: int | None,
        history: int | None,
    ) -> None:
        limits = get_limits(tier)
        assert limits.sessions_per_week == sessions
        assert limits.max_duration_min == minutes
        assert limits.device_integrations == devices
        assert limits.history_days == history

    def test_limits_per_tier(self) -> None:
        assert get_limits(Tier.FREE).sessions_per_week == 3
        assert get_limits(Tier.ENTERPRISE).sessions_per_week is None
        assert get_limits(Tier.ENTERPRISE).max_duration_min == 999

    def test_frontend_gates(self) -> None:
        gates = get_frontend_gates()
        assert gates["tab:frequencies"] == "free"
        assert gates["scpn_live_bridge"] == "pro"

    def test_tier_info_table(self) -> None:
        info = get_tier_info()
        assert len(info) == 4
        premium = next(row for row in info if row["tier"] == "premium")
        assert premium["monthly"] == 9.99
        assert all(row["currency"] == "chf" for row in info)
        assert [item["feature"] for item in premium["features"]] == [
            "device_integration",
            "tab:analytics",
            "tab:biofeedback",
            "tab:cymatics",
        ]
        listed = [item for row in info for item in row["features"]]
        assert {item["feature"]: item["title"] for item in listed} == {
            key: feature.title for key, feature in PLAN_FEATURES.items()
        }

    def test_enterprise_has_a_contact_and_no_figures(self) -> None:
        rows = {row["tier"]: row for row in get_tier_info()}
        assert rows["enterprise"]["contact"] == "protoscience@anulum.li"
        assert set(rows["enterprise"]["limits"].values()) == {None}
        assert [rows[name]["contact"] for name in ("free", "premium", "pro")] == [None] * 3


class TestParseTier:
    def test_valid(self) -> None:
        assert parse_tier("PRO") == Tier.PRO

    def test_lowercase(self) -> None:
        assert parse_tier("premium") == Tier.PREMIUM

    def test_invalid_defaults_to_free(self) -> None:
        assert parse_tier("nonsense") == Tier.FREE
        assert parse_tier("") == Tier.FREE
