# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compatibility Policy Tests
"""Real registry-contract tests for every retained compatibility family."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi import APIRouter
from starlette.routing import WebSocketRoute

from fluctara.api.v1.legacy_api_policy import (
    COMPATIBILITY_FAMILY_POLICIES,
    ClientUsageEvidence,
    CompatibilityDecision,
    CompatibilityFamilyPolicy,
    route_contract_count,
    route_contract_sha256,
    validate_compatibility_policy,
)
from fluctara.api.v1.registry import ROUTERS


def _live_registrations() -> dict[tuple[str, str], Any]:
    return {(registration._module, registration._attr): registration for registration in ROUTERS}


def test_every_compatibility_owner_is_registered_and_contract_locked() -> None:
    """Load every governed router and verify its exact real method/path contract."""

    registrations = _live_registrations()
    selectors = {policy.selector for policy in COMPATIBILITY_FAMILY_POLICIES}
    assert len(COMPATIBILITY_FAMILY_POLICIES) == 80
    assert len(selectors) == 80

    for policy in COMPATIBILITY_FAMILY_POLICIES:
        registration = registrations[policy.selector]
        router = registration.load()
        assert router.prefix == policy.route_prefix
        assert route_contract_count(router.routes) == policy.route_count
        assert route_contract_sha256(router.routes) == policy.route_contract_sha256


def test_source_inventory_and_owner_keep_decision_are_complete() -> None:
    """Bind all 76 implementation owners to the explicit retained-route decision."""

    source_roots = {
        path.stem if path.is_file() else path.name
        for path in Path("src/fluctara/api/v1").glob("*compat*")
        if path.name != "__pycache__"
    }
    governed_roots = {
        policy.implementation_module.rsplit(".", 1)[-1] for policy in COMPATIBILITY_FAMILY_POLICIES
    }
    assert len(source_roots) == 76
    assert governed_roots == source_roots
    assert validate_compatibility_policy(COMPATIBILITY_FAMILY_POLICIES) == ()
    assert {policy.decision for policy in COMPATIBILITY_FAMILY_POLICIES} == {
        CompatibilityDecision.KEEP
    }
    assert {policy.decision_owner for policy in COMPATIBILITY_FAMILY_POLICIES} == {"Miroslav Šotek"}
    assert {policy.review_due for policy in COMPATIBILITY_FAMILY_POLICIES} == {date(2027, 2, 28)}
    assert {policy.usage_evidence for policy in COMPATIBILITY_FAMILY_POLICIES} == {
        ClientUsageEvidence.ROUTE_TELEMETRY_UNAVAILABLE_OWNER_KEEP
    }
    assert all(policy.expires_on is None for policy in COMPATIBILITY_FAMILY_POLICIES)


def test_ungoverned_new_compatibility_registration_is_rejected() -> None:
    """Require every live compatibility source owner to have a policy record."""

    implementation_modules = {
        policy.implementation_module for policy in COMPATIBILITY_FAMILY_POLICIES
    }
    live_compatibility_modules = {
        registration._module
        for registration in ROUTERS
        if "compat" in registration._module.rsplit(".", 1)[-1]
    }
    wrapper_modules = {
        "fluctara.api.v1.eeg_compat",
        "fluctara.api.v1.effectiveness_compat",
        "fluctara.api.v1.gamma_compat",
        "fluctara.api.v1.wearablescompat",
    }
    assert implementation_modules == live_compatibility_modules | wrapper_modules


def test_route_contract_hash_rejects_empty_and_non_rest_surfaces() -> None:
    """Fail closed when a claimed compatibility router has no REST contract."""

    with pytest.raises(ValueError, match="at least one route"):
        route_contract_sha256(())

    async def websocket_endpoint(websocket: Any) -> None:
        await websocket.close()

    with pytest.raises(TypeError, match="REST routes only"):
        route_contract_sha256((WebSocketRoute("/ws", websocket_endpoint),))


def _base_policy() -> CompatibilityFamilyPolicy:
    return CompatibilityFamilyPolicy(
        module="fluctara.api.v1.examplecompat",
        router_attribute="router",
        implementation_module="fluctara.api.v1.examplecompat",
        route_prefix="/api/v1/example",
        route_count=1,
        route_contract_sha256="a" * 64,
        decision=CompatibilityDecision.KEEP,
        decision_owner="Named owner",
        decision_date=date(2026, 8, 28),
        review_due=date(2027, 2, 28),
        usage_evidence=ClientUsageEvidence.ROUTE_TELEMETRY_UNAVAILABLE_OWNER_KEEP,
    )


@pytest.mark.parametrize(
    ("policies", "finding"),
    [
        ((), "policy has no families"),
        ((_base_policy(), _base_policy()), "duplicate compatibility selector"),
        ((replace(_base_policy(), decision_owner=" "),), "decision owner is empty"),
        (
            (replace(_base_policy(), review_due=date(2026, 8, 28)),),
            "review date must follow decision date",
        ),
        (
            (replace(_base_policy(), decision=CompatibilityDecision.SUNSET),),
            "sunset decision has no expiry",
        ),
        (
            (
                replace(
                    _base_policy(),
                    decision=CompatibilityDecision.SUNSET,
                    expires_on=date(2026, 8, 28),
                ),
            ),
            "expiry must follow decision date",
        ),
        ((replace(_base_policy(), route_count=0),), "route count must be positive"),
        ((replace(_base_policy(), route_prefix="relative"),), "route prefix must be absolute"),
        ((replace(_base_policy(), route_contract_sha256="short"),), "not lowercase SHA-256"),
        ((replace(_base_policy(), route_contract_sha256="G" * 64),), "not lowercase SHA-256"),
    ],
)
def test_policy_validation_rejects_malformed_records(
    policies: tuple[CompatibilityFamilyPolicy, ...], finding: str
) -> None:
    """Reject every incomplete lifecycle field independently."""

    assert any(finding in item for item in validate_compatibility_policy(policies))


def test_policy_validation_accepts_a_bounded_sunset() -> None:
    """Allow sunset only when the owner records a future expiry."""

    policy = replace(
        _base_policy(),
        decision=CompatibilityDecision.SUNSET,
        expires_on=date(2027, 1, 31),
    )
    assert validate_compatibility_policy((policy,)) == ()


def test_hash_flattens_included_router_groups() -> None:
    """Treat FastAPI included-router proxies as their concrete REST routes."""

    child = APIRouter(prefix="/api/v1/child")

    @child.get("/status")
    def status() -> dict[str, bool]:
        return {"ok": True}

    parent = APIRouter()
    parent.include_router(child)
    assert route_contract_sha256(parent.routes) == route_contract_sha256(child.routes)
