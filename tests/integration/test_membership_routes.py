# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Membership Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/membership`` route module.

Drives the real membership HTTP surface through ``TestClient`` against the live
``fluctara.platform.membership`` tables (no mocks): the tier catalogue, per-tier
limits, feature-gate checks, longest-prefix API-path checks, and the frontend
gate map. Asserts the real response bodies and every branch of the route module
(valid tier vs. unknown-tier ``KeyError`` fallback for each check), plus the
production auth contract enforced by ``AuthMiddleware`` — ``/tiers`` is public
(``EXEMPT_PREFIXES``) while every other membership route requires a valid access
token (missing -> 401 ``Not authenticated``; malformed -> 401 ``Invalid or
expired token``). Tier-ordering / feature-gate logic itself lives in
``tests/unit/test_membership.py``; this file pins the HTTP route contract.
"""

from __future__ import annotations

from functools import cache

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from fluctara.platform.auth import create_token
from fluctara.platform.membership import FEATURE_GATES
from fluctara.server import _AUTH_SECRET, create_app


@cache
def _app() -> FastAPI:
    """Build the read-only catalogue once while keeping client credentials separate."""
    return create_app()


def _client(subject: str = "membership_user") -> TestClient:
    """Return a TestClient carrying a valid access token for ``subject``."""
    c = TestClient(_app())
    c.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return c


def _anon_client() -> TestClient:
    """Return a TestClient with no Authorization header."""
    return TestClient(_app())


class TestTiersCatalogue:
    """Check the public catalogue without creating a signed session."""

    def test_tiers_is_public_and_lists_all_four_ordered(self) -> None:
        """Keep the four plans ordered by increasing access level."""
        # /tiers is the only membership route in EXEMPT_PREFIXES -> no token needed.
        r = _anon_client().get("/api/v1/membership/tiers")
        assert r.status_code == 200
        tiers = r.json()["tiers"]
        assert [t["tier"] for t in tiers] == ["free", "premium", "pro", "enterprise"]
        assert [t["level"] for t in tiers] == [0, 1, 2, 3]

    def test_tiers_pricing_and_limits_shape(self) -> None:
        """Verify currency, billing intervals and the five public limits."""
        rows = {
            t["tier"]: t for t in _anon_client().get("/api/v1/membership/tiers").json()["tiers"]
        }
        assert (rows["free"]["monthly"], rows["free"]["yearly"]) == (0, 0)
        assert (rows["premium"]["monthly"], rows["premium"]["yearly"]) == (9.99, 99.99)
        assert (rows["pro"]["monthly"], rows["pro"]["yearly"]) == (19.99, 199.99)
        assert all(row["currency"] == "chf" for row in rows.values())
        assert (rows["enterprise"]["monthly"], rows["enterprise"]["yearly"]) == (0, 0)
        # The catalogue limits view exposes five fields and hides api_requests_per_hour.
        assert set(rows["free"]["limits"]) == {
            "sessions_per_week",
            "max_duration_min",
            "device_integrations",
            "history_days",
            "expert_mode",
        }
        assert rows["free"]["limits"]["expert_mode"] is False
        assert rows["pro"]["limits"]["expert_mode"] is True


class TestTierLimits:
    """Compare individual plan lookups with the public catalogue."""

    def test_catalogue_and_limits_share_nullable_allowances(self) -> None:
        """Keep uncapped allowances explicit in both representations."""
        client = _client()
        rows = client.get("/api/v1/membership/tiers").json()["tiers"]
        for row in rows:
            response = client.get(f"/api/v1/membership/limits/{row['tier']}")
            assert response.status_code == 200
            assert response.json() == {"tier": row["tier"], **row["limits"]}
        pro = next(row for row in rows if row["tier"] == "pro")
        assert pro["limits"] == {
            "sessions_per_week": None,
            "max_duration_min": 120,
            "device_integrations": None,
            "history_days": None,
            "expert_mode": True,
        }

    def test_free_limits_exact_values(self) -> None:
        """Pin the baseline session and history caps for a new account."""
        r = _client().get("/api/v1/membership/limits/free")
        assert r.status_code == 200
        assert r.json() == {
            "tier": "free",
            "sessions_per_week": 3,
            "max_duration_min": 20,
            "device_integrations": 0,
            "history_days": 7,
            "expert_mode": False,
        }

    def test_premium_limits_exact_values(self) -> None:
        """Distinguish the uncapped weekly allowance from the duration limit."""
        assert _client().get("/api/v1/membership/limits/premium").json() == {
            "tier": "premium",
            "sessions_per_week": None,
            "max_duration_min": 60,
            "device_integrations": 3,
            "history_days": 90,
            "expert_mode": True,
        }

    def test_tier_name_is_case_insensitive(self) -> None:
        """Resolve mixed case while echoing the caller's spelling."""
        # Route upper-cases the name but echoes the raw path segment back.
        r = _client().get("/api/v1/membership/limits/Pro")
        assert r.status_code == 200
        body = r.json()
        assert body["tier"] == "Pro"
        assert body["sessions_per_week"] is None
        assert body["max_duration_min"] == 120

    def test_unknown_tier_returns_error_object(self) -> None:
        """Preserve the legacy HTTP 200 error body for an unknown plan."""
        r = _client().get("/api/v1/membership/limits/platinum")
        assert r.status_code == 200
        assert r.json() == {"error": "Unknown tier: platinum"}

    def test_limits_requires_authentication(self) -> None:
        """Require a bearer token even for an individual Free lookup."""
        r = _anon_client().get("/api/v1/membership/limits/free")
        assert r.status_code == 401
        assert r.json() == {"detail": "Not authenticated"}


class TestFeatureCheck:
    """Compare supplied plan names against the feature table."""

    def test_gated_feature_allowed_at_or_above_required_tier(self) -> None:
        """Include lower-tier features when evaluating Pro."""
        r = _client().get("/api/v1/membership/check/feature/expert_mode?tier=PRO")
        assert r.status_code == 200
        assert r.json() == {"feature": "expert_mode", "tier": "PRO", "allowed": True}

    def test_gated_feature_denied_below_required_tier(self) -> None:
        """Keep expert mode outside the Free catalogue."""
        assert (
            _client()
            .get("/api/v1/membership/check/feature/expert_mode?tier=FREE")
            .json()["allowed"]
            is False
        )

    def test_feature_tier_defaults_to_free(self) -> None:
        """Use Free when the comparison omits its tier."""
        r = _client().get("/api/v1/membership/check/feature/expert_mode")
        assert r.json() == {"feature": "expert_mode", "tier": "FREE", "allowed": False}

    def test_enterprise_only_feature(self) -> None:
        """Separate the SDK allowance from the Pro feature set."""
        c = _client()
        assert (
            c.get("/api/v1/membership/check/feature/white_label_sdk?tier=PRO").json()["allowed"]
            is False
        )
        assert (
            c.get("/api/v1/membership/check/feature/white_label_sdk?tier=ENTERPRISE").json()[
                "allowed"
            ]
            is True
        )

    def test_ungated_feature_is_open_to_free(self) -> None:
        """Apply the documented open default to unlisted features."""
        assert (
            _client()
            .get("/api/v1/membership/check/feature/no_such_feature?tier=FREE")
            .json()["allowed"]
            is True
        )

    def test_unknown_tier_denies_with_reason(self) -> None:
        """Keep an invalid tier distinct from an ordinary feature denial."""
        r = _client().get("/api/v1/membership/check/feature/expert_mode?tier=BOGUS")
        assert r.status_code == 200
        assert r.json() == {"allowed": False, "reason": "Unknown tier: BOGUS"}

    def test_feature_check_requires_authentication(self) -> None:
        """Reject anonymous comparisons before reading feature rules."""
        r = _anon_client().get("/api/v1/membership/check/feature/expert_mode?tier=PRO")
        assert r.status_code == 401


class TestApiPathCheck:
    """Exercise catalogue path comparisons independently of account rights."""

    def test_v1_path_open_to_free(self) -> None:
        """Keep version one generally available in the catalogue."""
        r = _client().get("/api/v1/membership/check/path?path=/api/v1/data&tier=FREE")
        assert r.status_code == 200
        assert r.json() == {"path": "/api/v1/data", "tier": "FREE", "allowed": True}

    def test_pro_gated_path_denied_to_free_allowed_to_pro(self) -> None:
        """Check both sides of the clinical tier threshold."""
        c = _client()
        assert (
            c.get("/api/v1/membership/check/path?path=/api/v3/clinical/x&tier=FREE").json()[
                "allowed"
            ]
            is False
        )
        assert (
            c.get("/api/v1/membership/check/path?path=/api/v3/clinical/x&tier=PRO").json()[
                "allowed"
            ]
            is True
        )

    def test_scpn_path_requires_pro(self) -> None:
        """Check the SCPN prefix with adjacent plan levels."""
        c = _client()
        assert (
            c.get("/api/v1/membership/check/path?path=/api/v3/scpn/live&tier=PREMIUM").json()[
                "allowed"
            ]
            is False
        )
        assert (
            c.get("/api/v1/membership/check/path?path=/api/v3/scpn/live&tier=PRO").json()["allowed"]
            is True
        )

    def test_unmatched_path_defaults_to_free_access(self) -> None:
        """Leave well-formed paths outside the catalogue open."""
        assert (
            _client()
            .get("/api/v1/membership/check/path?path=/nothing/here&tier=FREE")
            .json()["allowed"]
            is True
        )

    def test_path_tier_defaults_to_free(self) -> None:
        """Compare paths against Free unless a tier is explicit."""
        r = _client().get("/api/v1/membership/check/path?path=/api/v3/scpn/live")
        assert r.json() == {"path": "/api/v3/scpn/live", "tier": "FREE", "allowed": False}

    def test_unknown_tier_denies_with_reason(self) -> None:
        """Deny an unknown tier even on a normally open path."""
        r = _client().get("/api/v1/membership/check/path?path=/api/v1/data&tier=BOGUS")
        assert r.json() == {"allowed": False, "reason": "Unknown tier: BOGUS"}

    def test_path_check_requires_authentication(self) -> None:
        """Require authentication to compare an API path."""
        r = _anon_client().get("/api/v1/membership/check/path?path=/api/v1/data&tier=FREE")
        assert r.status_code == 401


class TestFrontendGates:
    """Check the complete mapping exposed to interface clients."""

    def test_gates_map_covers_every_feature_gate(self) -> None:
        """Resolve representative entries from each level and verify map size."""
        r = _client().get("/api/v1/membership/gates")
        assert r.status_code == 200
        gates = r.json()["gates"]
        assert len(gates) == len(FEATURE_GATES)
        assert set(gates.values()) <= {"free", "premium", "pro", "enterprise"}
        assert gates["tab:frequencies"] == "free"
        assert gates["expert_mode"] == "premium"
        assert gates["tab:clinical"] == "pro"
        assert gates["white_label_sdk"] == "enterprise"

    def test_gates_requires_authentication(self) -> None:
        """Keep the gate map behind the authentication boundary."""
        assert _anon_client().get("/api/v1/membership/gates").status_code == 401


class TestAuthContract:
    """Exercise token validation through the deployed middleware chain."""

    def test_malformed_token_is_rejected(self) -> None:
        """Reject an invalid bearer credential before returning a gate map."""
        c = TestClient(_app())
        c.headers["Authorization"] = "Bearer not-a-real-token"
        r = c.get("/api/v1/membership/gates")
        assert r.status_code == 401
        assert r.json() == {"detail": "Invalid or expired token"}


@pytest.mark.parametrize(
    "path",
    [
        "",
        "api/v3/clinical/x",
        "https://example.org/api/v3/clinical/x",
        "//api/v3/clinical/x",
        "/api//v3/clinical/x",
        "/api/v1/../v3/clinical/x",
        "/api/./v3/clinical/x",
        "/api/v3/clinical?foo=bar",
        "/api/v3/clinical#anchor",
        "/api/v3/clinical x",
        "/api\\v3\\clinical",
        "/api%2Fv3%2Fclinical",
    ],
)
def test_ambiguous_path_cannot_report_free_access(path: str) -> None:
    """Refuse inputs that are not decoded absolute paths before comparing tiers."""
    response = _client().get("/api/v1/membership/check/path", params={"path": path})
    assert response.status_code == 422
    assert "allowed" not in response.json()


def test_catalogue_response_schemas_match_wire_data() -> None:
    """Validate successful and unknown-tier payloads against the published API."""
    spec = _app().openapi()
    client = _client()
    prefix = "/api/v1/membership"
    for template, request, invalid in [
        ("/tiers", "/tiers", {"tiers": [{"tier": "pro"}]}),
        ("/limits/{tier_name}", "/limits/pro", {"tier": "pro"}),
        ("/limits/{tier_name}", "/limits/missing", {"error": 0}),
        ("/gates", "/gates", {}),
        ("/gates", "/gates", {"gates": {"expert_mode": False}}),
        ("/check/feature/{feature}", "/check/feature/expert_mode", {"allowed": False}),
        (
            "/check/feature/{feature}",
            "/check/feature/x?tier=bad",
            {"allowed": True, "reason": "bad"},
        ),
        ("/check/path", "/check/path?path=/api/v3/sdk-core/", {"allowed": "true"}),
        ("/check/path", "/check/path?path=/&tier=bad", {"allowed": True, "reason": "bad"}),
    ]:
        operation = spec["paths"][prefix + template]["get"]
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        validator = Draft202012Validator({"components": spec["components"], **schema})
        response = client.get(prefix + request)
        assert response.status_code == 200
        validator.validate(response.json())
        assert not validator.is_valid(invalid), template
        assert operation["description"]
