# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Consent for local LSL publication
"""Check each account-scoped publication against the current processing decision."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from types import CodeType
from uuid import uuid4

import pytest

from fluctara.devices.errors import BiometricChoiceRequiredError
from fluctara.devices.neuro.lsl_adapter import LslStimulusOutlet
from fluctara.privacy.registry import ProcessingAction, notice_version_for
from fluctara.privacy.rights import ProcessingGate, RightsJobStore
from tests.unit._device_events import at_entry

_PURPOSE = "PUR-BIOMETRIC"
_NOTICE = notice_version_for(_PURPOSE)


def _choice(store: RightsJobStore, owner: str, granted: bool) -> None:
    """Commit the decision in the rights journal used by the publisher."""
    store.record_grant(
        owner,
        _PURPOSE,
        _NOTICE,
        granted=granted,
        decision_code="test.granted" if granted else "test.withdrawn",
    )


def _biometric_check(store: RightsJobStore) -> Callable[[str], bool]:
    """Use the project processing gate and the current notice for each decision."""
    gate = ProcessingGate(store)

    def allowed(account: str) -> bool:
        """Return the real collection decision for this account."""
        return gate.check(
            account, _PURPOSE, _NOTICE, ProcessingAction.COLLECT, requested_subject_id=account
        ).allowed

    return allowed


def _send(outlet: LslStimulusOutlet, operation: str) -> None:
    """Exercise both individual streams and the paired sample."""
    if operation == "stimulus":
        outlet.push_stimulus(carrier_hz=180.0, beat_hz=10.0, am_envelope=0.5)
    elif operation == "metrics":
        outlet.push_metrics(order_parameter_r=0.65, trust_gate_state=1)
    else:
        assert operation == "snapshot"
        outlet.push_snapshot(
            carrier_hz=180.0,
            beat_hz=10.0,
            am_envelope=0.5,
            order_parameter_r=0.65,
            trust_gate_state=1,
        )


@pytest.mark.parametrize("operation", ["stimulus", "metrics", "snapshot"])
def test_withdrawal_stops_the_open_pair_before_the_next_send(operation: str) -> None:
    """A different account's grant never permits publication or keeps a revoked pair alive."""
    owner = f"owner-{uuid4().hex}"
    with closing(RightsJobStore(":memory:")) as store:
        _choice(store, "another", True)
        outlet = LslStimulusOutlet(
            owner=owner,
            biometric_consent_checker=_biometric_check(store),
            stimulus_name=f"stim-{uuid4().hex}",
            metrics_name=f"metrics-{uuid4().hex}",
        )
        with pytest.raises(BiometricChoiceRequiredError):
            outlet.open()
        assert not outlet.is_open
        _choice(store, owner, True)
        with outlet:
            assert outlet.is_open
            _send(outlet, operation)
            _choice(store, owner, False)
            with pytest.raises(BiometricChoiceRequiredError):
                _send(outlet, operation)
            assert not outlet.is_open
            _choice(store, owner, True)
            with pytest.raises(RuntimeError, match="not open"):
                _send(outlet, operation)
            outlet.open()
            _send(outlet, operation)
        assert not outlet.is_open


@pytest.mark.parametrize("missing", ["owner", "checker"])
def test_partial_account_configuration_cannot_open_the_pair(missing: str) -> None:
    """Only a fully unscoped local outlet can omit both account settings."""
    with closing(RightsJobStore(":memory:")) as store:
        _choice(store, "owner", True)
        outlet = LslStimulusOutlet(
            owner=None if missing == "owner" else "owner",
            biometric_consent_checker=None if missing == "checker" else _biometric_check(store),
        )
        try:
            with pytest.raises(BiometricChoiceRequiredError):
                outlet.open()
            assert not outlet.is_open
        finally:
            outlet.close()


@pytest.mark.parametrize("reopen", [False, True])
def test_a_sample_cannot_follow_its_account_check_into_another_session(reopen: bool) -> None:
    """Close during a real journal read and never forward a pending sample after reopening."""
    owner = "publisher"
    with closing(RightsJobStore(":memory:")) as store:
        _choice(store, owner, True)
        with LslStimulusOutlet(
            owner=owner, biometric_consent_checker=_biometric_check(store)
        ) as outlet:
            retired = False

            def retire_session(_method: CodeType) -> None:
                """End the current session at the processing boundary."""
                nonlocal retired
                if not retired:
                    retired = True
                    outlet.close()
                    if reopen:
                        outlet.open()

            with (
                at_entry(retire_session, ProcessingGate.check.__code__),
                pytest.raises(RuntimeError, match="not open"),
            ):
                _send(outlet, "snapshot")
            assert retired
            assert outlet.is_open is reopen
            if reopen:
                _send(outlet, "snapshot")
