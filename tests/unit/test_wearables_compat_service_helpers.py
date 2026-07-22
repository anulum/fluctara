# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility Service Helper Tests
"""Direct branch coverage for the pure helpers of the wearables compat service.

The route tests exercise the connected happy paths; these unit tests pin the
classifier / parser boundaries and the module-level coercers that the routes
reach only obliquely, so every branch (rest/low/medium/high, rising/falling,
unsupported provider, reversed date range, empty mean) is asserted directly.
"""

from __future__ import annotations

import hmac
from datetime import date
from hashlib import sha256

import pytest

from fluctara.devices import wearables_compat as wc
from fluctara.devices.wearables_compat import (
    WearablesCompatibilityService,
    WebhookConfigurationError,
    _masked_username,
    _mean,
    _numeric_sample_value,
)


@pytest.fixture
def service() -> WearablesCompatibilityService:
    return WearablesCompatibilityService()


class TestModuleLevelHelpers:
    def test_mean_empty_is_zero(self) -> None:
        assert _mean([]) == 0.0

    def test_mean_python_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Force the non-accelerated path so the pure-Python branch is covered
        # even when the Rust engine is installed.
        monkeypatch.setattr(wc, "_HAS_RUST", False)
        assert _mean([2.0, 4.0]) == 3.0

    def test_masked_username_without_domain(self) -> None:
        assert _masked_username("localonly") == "lo***"

    def test_masked_username_with_domain(self) -> None:
        assert _masked_username("alice@example.com") == "al***@example.com"

    def test_masked_username_short_local_part(self) -> None:
        assert _masked_username("a@example.com") == "a***@example.com"

    @pytest.mark.parametrize("good", ["88", 72, 99.5, "120.5"])
    def test_numeric_sample_value_valid(self, good: str | int | float) -> None:
        assert _numeric_sample_value(good, "hr_bpm") == float(good)

    @pytest.mark.parametrize("bad", ["abc", None, [1], {"x": 1}])
    def test_numeric_sample_value_bad_raises(self, bad: object) -> None:
        with pytest.raises(ValueError, match="hr_bpm.*must be numeric"):
            _numeric_sample_value(bad, "hr_bpm")

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), "nan", "inf"])
    def test_numeric_sample_value_non_finite_raises(self, bad: object) -> None:
        # float() accepts these without raising, so the except guard alone
        # failed open and one NaN sample poisoned the day's aggregates.
        with pytest.raises(ValueError, match="hr_bpm.*must be finite"):
            _numeric_sample_value(bad, "hr_bpm")


class TestClassifierBoundaries:
    @pytest.mark.parametrize(
        ("level", "expected"),
        [
            (10, "rest"),
            (24, "rest"),
            (25, "low"),
            (49, "low"),
            (50, "medium"),
            (74, "medium"),
            (75, "high"),
            (100, "high"),
        ],
    )
    def test_stress_category(
        self, service: WearablesCompatibilityService, level: int, expected: str
    ) -> None:
        assert service._stress_category(level) == expected

    @pytest.mark.parametrize(
        ("score", "expected"),
        [
            (80.0, "optimal"),
            (67.0, "optimal"),
            (50.0, "moderate"),
            (34.0, "moderate"),
            (20.0, "low"),
            (0.0, "low"),
        ],
    )
    def test_recovery_status(
        self, service: WearablesCompatibilityService, score: float, expected: str
    ) -> None:
        assert service._recovery_status(score) == expected

    @pytest.mark.parametrize("score", [90.0, 67.0, 50.0, 34.0, 10.0, 0.0])
    def test_readiness_recommendation_never_empty(
        self, service: WearablesCompatibilityService, score: float
    ) -> None:
        assert service._readiness_recommendation(score)

    def test_readiness_recommendation_low_branch(
        self, service: WearablesCompatibilityService
    ) -> None:
        assert "rest" in service._readiness_recommendation(10.0).lower()

    @pytest.mark.parametrize(
        ("delta", "expected"),
        [
            (20.0, "rising_fast"),
            (12.0, "rising_fast"),
            (6.0, "rising"),
            (4.0, "rising"),
            (0.0, "steady"),
            (-4.0, "falling"),
            (-12.0, "falling_fast"),
            (-30.0, "falling_fast"),
        ],
    )
    def test_glucose_trend(
        self, service: WearablesCompatibilityService, delta: float, expected: str
    ) -> None:
        assert service._glucose_trend(delta) == expected

    @pytest.mark.parametrize(
        ("delta", "arrow"),
        [(20.0, "↑↑"), (6.0, "↑"), (0.0, "→"), (-6.0, "↓"), (-20.0, "↓↓")],
    )
    def test_trend_arrow(
        self, service: WearablesCompatibilityService, delta: float, arrow: str
    ) -> None:
        assert service._trend_arrow(delta) == arrow

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (50.0, "low"),
            (69.0, "low"),
            (70.0, "in_range"),
            (180.0, "in_range"),
            (181.0, "high"),
            (250.0, "high"),
        ],
    )
    def test_glucose_status(
        self, service: WearablesCompatibilityService, value: float, expected: str
    ) -> None:
        assert service._glucose_status(value) == expected


class TestProviderAndDateGuards:
    def test_canonical_apple_data_type(self, service: WearablesCompatibilityService) -> None:
        assert service._canonical_apple_data_type("hr") == "heart_rate"
        assert service._canonical_apple_data_type("rr") == "hrv"
        assert service._canonical_apple_data_type("steps") == "steps"

    def test_new_wearable_client_supported(self, service: WearablesCompatibilityService) -> None:
        assert service._new_wearable_client("garmin") is not None
        assert service._new_wearable_client("whoop") is not None

    def test_new_wearable_client_unsupported_raises(
        self, service: WearablesCompatibilityService
    ) -> None:
        with pytest.raises(ValueError, match="Unsupported wearable provider"):
            service._new_wearable_client("bogus")

    def test_wearable_scope_string_and_list(self, service: WearablesCompatibilityService) -> None:
        assert "sleep_data" in service._wearable_scope_string("garmin")
        assert "read:recovery" in service._wearable_scope_list("whoop")

    def test_wearable_scope_string_unsupported_raises(
        self, service: WearablesCompatibilityService
    ) -> None:
        with pytest.raises(ValueError, match="Unsupported wearable provider"):
            service._wearable_scope_string("bogus")

    def test_terra_dates_single_day(self, service: WearablesCompatibilityService) -> None:
        assert service._terra_dates(date(2026, 1, 1), None) == [date(2026, 1, 1)]

    def test_terra_dates_inclusive_range(self, service: WearablesCompatibilityService) -> None:
        days = service._terra_dates(date(2026, 1, 1), date(2026, 1, 3))
        assert days == [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)]

    def test_terra_dates_reversed_raises(self, service: WearablesCompatibilityService) -> None:
        with pytest.raises(ValueError, match="on or after"):
            service._terra_dates(date(2026, 1, 5), date(2026, 1, 1))


class TestTerraSignatureVerification:
    def test_empty_signature_is_false(self, service: WearablesCompatibilityService) -> None:
        assert service._terra_verify_signature("payload", "", "secret") is False

    def test_matching_digest_is_true(self, service: WearablesCompatibilityService) -> None:
        payload, secret = '{"type":"auth"}', "s3cr3t"
        digest = hmac.new(secret.encode(), payload.encode(), sha256).hexdigest()
        assert service._terra_verify_signature(payload, digest, secret) is True
        assert service._terra_verify_signature(payload, f"sha256={digest}", secret) is True

    def test_wrong_digest_is_false(self, service: WearablesCompatibilityService) -> None:
        assert service._terra_verify_signature("payload", "deadbeef", "secret") is False


class TestTerraWebhookFailClosed:
    """The webhook processor refuses an unverifiable payload rather than trusting it."""

    SECRET = "unit-terra-secret"

    def test_missing_secret_raises_configuration_error(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FLUCTARA_TERRA_SIGNING_SECRET", raising=False)
        with pytest.raises(WebhookConfigurationError, match="signing secret is not configured"):
            service.terra_process_webhook('{"type":"ping"}', "any-signature")

    def test_bad_signature_raises_value_error(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", self.SECRET)
        with pytest.raises(ValueError, match="Invalid webhook signature"):
            service.terra_process_webhook('{"type":"ping"}', "wrong")

    def test_valid_signature_is_processed(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", self.SECRET)
        payload = '{"type":"ping"}'
        signature = hmac.new(self.SECRET.encode(), payload.encode(), sha256).hexdigest()
        result = service.terra_process_webhook(payload, signature)
        assert result["event_type"] == "ping"
