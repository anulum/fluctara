# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Membership
"""Tests for membership tiers and feature gating.

Covers tier ordering and access checks, feature gates including the
ungated-feature pass, the longest-prefix API path matching with the
unmatched-path default, per-tier limits, the frontend gate map, the tier
info table, and tier parsing across valid, lower-case and invalid inputs.
The module is pure logic with no Rust path.
"""

from __future__ import annotations

import pytest

from fluctara.platform.membership import (
    Tier,
    can_access,
    check_api_path,
    check_feature,
    get_frontend_gates,
    get_limits,
    get_tier_info,
    parse_tier,
)


class TestAccess:
    def test_can_access_ordering(self) -> None:
        assert can_access(Tier.PRO, Tier.PREMIUM) is True
        assert can_access(Tier.FREE, Tier.PREMIUM) is False
        assert can_access(Tier.PREMIUM, Tier.PREMIUM) is True


class TestFeatureGates:
    def test_free_feature(self) -> None:
        assert check_feature(Tier.FREE, "tab:frequencies") is True

    def test_premium_feature_gated(self) -> None:
        assert check_feature(Tier.FREE, "expert_mode") is False
        assert check_feature(Tier.PREMIUM, "expert_mode") is True

    def test_enterprise_feature(self) -> None:
        assert check_feature(Tier.PRO, "white_label_sdk") is False
        assert check_feature(Tier.ENTERPRISE, "white_label_sdk") is True

    def test_unknown_feature_is_open(self) -> None:
        assert check_feature(Tier.FREE, "no_such_feature") is True


class TestApiGates:
    def test_longest_prefix_match(self) -> None:
        assert check_api_path(Tier.FREE, "/api/v1/data") is True
        assert check_api_path(Tier.FREE, "/api/v3/coach/chat") is False
        assert check_api_path(Tier.PREMIUM, "/api/v3/coach/chat") is True
        assert check_api_path(Tier.PREMIUM, "/api/v3/scpn/live") is False
        assert check_api_path(Tier.PRO, "/api/v3/scpn/live") is True

    def test_unmatched_path_defaults_to_free(self) -> None:
        assert check_api_path(Tier.FREE, "/unknown/path") is True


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
        assert get_limits(Tier.PRO).expert_mode is True

    def test_frontend_gates(self) -> None:
        gates = get_frontend_gates()
        assert gates["tab:frequencies"] == "free"
        assert gates["tab:clinical"] == "pro"

    def test_tier_info_table(self) -> None:
        info = get_tier_info()
        assert len(info) == 4
        premium = next(row for row in info if row["tier"] == "premium")
        assert premium["monthly"] == 9.99
        assert all(row["currency"] == "chf" for row in info)
        assert premium["limits"]["expert_mode"] is True


class TestParseTier:
    def test_valid(self) -> None:
        assert parse_tier("PRO") == Tier.PRO

    def test_lowercase(self) -> None:
        assert parse_tier("premium") == Tier.PREMIUM

    def test_invalid_defaults_to_free(self) -> None:
        assert parse_tier("nonsense") == Tier.FREE
        assert parse_tier("") == Tier.FREE
