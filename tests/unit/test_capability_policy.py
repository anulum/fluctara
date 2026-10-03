# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Current-rights capability policy tests
"""Verify public policy decisions against the existing commercial catalogue."""

import pytest

from fluctara.platform.capability_policy import CATALOGUE_ALIASES, decide_capability
from fluctara.platform.membership import FEATURE_GATES, Tier


@pytest.mark.parametrize("tier", [None, *Tier])
def test_catalogue_aliases_preserve_each_existing_threshold(tier: Tier | None) -> None:
    """All exact aliases share semantics; no unknown identifier inherits a gate."""
    for legacy, canonical in CATALOGUE_ALIASES.items():
        result = decide_capability(canonical, tier)
        assert result == decide_capability(legacy, tier)
        assert result.minimum_tier == FEATURE_GATES[legacy].name
        assert result.effect == (
            "unavailable" if tier is None else "allow" if tier >= FEATURE_GATES[legacy] else "deny"
        )
        assert result.scope == "catalogue"
    assert decide_capability("catalogue.unknown", tier).effect == "deny"
    assert decide_capability("EXPERT_MODE", tier).reason == "unknown_capability"


@pytest.mark.parametrize("tier", [None, *Tier])
def test_operations_keep_asset_resource_and_qualification_owners(tier: Tier | None) -> None:
    """Even Enterprise must pass independent runtime and acquired-asset checks."""
    for capability in (
        "listening.stream.start",
        "listening.local.start",
        "studio.generator.render",
        "model.lif.workspace",
        "practice.arsis.workspace",
        "practice.ssgf.workspace",
        "practice.sleep.journal",
        "insight.findings.workspace",
    ):
        result = decide_capability(capability, tier)
        assert result.effect == "allow"
        assert result.reason == "existing_operation_policy"
        assert result.scope == "operation"
        assert len(result.requirements) >= 2
    purchase = decide_capability("purchase.programme.download", tier)
    assert purchase.effect == "unavailable"
    assert purchase.reason == "asset_context_required"
    assert "asset-specific-purchase" in purchase.requirements


def test_geometry_workspace_keeps_native_authentication_and_work_owners() -> None:
    """A registered numerical workbench does not introduce a commercial tier."""
    result = decide_capability("practice.ssgf.workspace", Tier.FREE)
    assert result.effect == "allow"
    assert result.minimum_tier is None
    assert result.requirements == (
        "account-authentication",
        "compiled-geometry-availability",
        "geometry-work-budget",
    )
