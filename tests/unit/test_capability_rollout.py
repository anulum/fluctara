# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability activation tests
"""Exercise explicit activation and reversible grandfathered rights metadata."""

from datetime import UTC, datetime

import pytest

from fluctara.platform.capability_rollout import resolve_rollout

MODE = "FLUCTARA_CAPABILITY_POLICY_MODE"
EFFECTIVE = "FLUCTARA_CAPABILITY_POLICY_EFFECTIVE_AT"
NOW = datetime(2026, 9, 8, tzinfo=UTC)


def test_activation_boundary_and_rollback_preserve_acquired_rights() -> None:
    """An exact effective instant activates policy; rollback changes no rights version."""
    default = resolve_rollout({}, NOW)
    assert default.policy_version == default.rights_version == "legacy-rights.v1"
    assert default.effective_at is None
    scheduled = {MODE: "current", EFFECTIVE: "2026-09-08T01:00:00+01:00"}
    before = resolve_rollout(scheduled, datetime(2026, 9, 7, tzinfo=UTC))
    current = resolve_rollout(scheduled, NOW)
    rollback = resolve_rollout({**scheduled, MODE: "baseline"}, NOW)
    assert before.policy_version == rollback.policy_version == default.policy_version
    assert current.policy_version == "current-rights.v1"
    assert current.rights_version == rollback.rights_version == default.rights_version
    assert current.effective_at == "2026-09-08T00:00:00+00:00"


@pytest.mark.parametrize(
    "settings",
    [
        {MODE: "unknown"},
        {MODE: "current"},
        {EFFECTIVE: "invalid"},
        {EFFECTIVE: "2026-09-08"},
        {EFFECTIVE: ""},
    ],
)
def test_bad_configuration_cannot_fabricate_an_active_policy(settings: dict[str, str]) -> None:
    """Missing and timezone-ambiguous activation must be repaired explicitly."""
    with pytest.raises(ValueError):
        resolve_rollout(settings, NOW)


def test_naive_server_clock_refused() -> None:
    """A timezone-free clock cannot select the correct rollout boundary."""
    with pytest.raises(ValueError, match="aware server clock"):
        resolve_rollout({}, datetime(2026, 9, 8))
