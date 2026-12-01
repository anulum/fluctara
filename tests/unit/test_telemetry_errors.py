# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Sentry Error Tracking
"""Tests for Sentry error-tracking initialisation.

Covers the skip paths (SDK absent, no DSN, empty DSN — all no-ops returning
``False``) and the initialise path with the SDK faked: the DSN, environment and
sample rate are passed through and ``send_default_pii`` is forced off so no user
data ever reaches the error sink. ``sentry_sdk`` is faked via ``MagicMock`` so
nothing is sent and no DSN is required.
"""

from __future__ import annotations

import inspect
from typing import Any
from unittest.mock import MagicMock

import pytest
from sentry_sdk.consts import ClientConstructor

from fluctara.telemetry import errors as errors_module
from fluctara.telemetry.errors import init_error_tracking


def _install_fake_sentry(monkeypatch: Any) -> Any:
    fake = MagicMock()
    monkeypatch.setattr(errors_module, "sentry_sdk", fake, raising=False)
    monkeypatch.setattr(errors_module, "HAS_SENTRY", True)
    return fake


class TestSkip:
    def test_no_sdk(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(errors_module, "HAS_SENTRY", False)
        assert init_error_tracking("https://k@example.test/1") is False

    def test_no_dsn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _install_fake_sentry(monkeypatch)
        assert init_error_tracking(None) is False

    def test_empty_dsn(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = _install_fake_sentry(monkeypatch)
        assert init_error_tracking("") is False
        fake.init.assert_not_called()


class TestInitialise:
    def test_initialises_with_pii_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = _install_fake_sentry(monkeypatch)
        assert init_error_tracking("https://k@example.test/1") is True
        fake.init.assert_called_once()
        kwargs = fake.init.call_args.kwargs
        assert kwargs["dsn"] == "https://k@example.test/1"
        assert kwargs["environment"] == "production"
        assert kwargs["send_default_pii"] is False
        assert kwargs["traces_sample_rate"] == 0.0

    def test_passes_environment_and_sample_rate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = _install_fake_sentry(monkeypatch)
        init_error_tracking(
            "https://k@example.test/1", environment="staging", traces_sample_rate=0.25
        )
        kwargs = fake.init.call_args.kwargs
        assert kwargs["environment"] == "staging"
        assert kwargs["traces_sample_rate"] == 0.25


class TestInstalledSdk:
    """The options the initialiser passes exist in the SDK the locks install."""

    def test_the_installed_sdk_accepts_every_option_passed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every keyword ``init_error_tracking`` passes is an option of the real client.

        The other tests fake ``sentry_sdk``, so they would still pass against a release
        that drops an option. Sentry 3 removed ``send_default_pii`` and raises on it,
        which would stop the app factory as soon as a DSN is configured.
        """
        accepted = inspect.signature(ClientConstructor.__init__).parameters
        fake = _install_fake_sentry(monkeypatch)
        init_error_tracking("https://k@example.test/1")
        passed = set(fake.init.call_args.kwargs)
        assert passed == {"dsn", "environment", "traces_sample_rate", "send_default_pii"}
        assert passed <= set(accepted)
