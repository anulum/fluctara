# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility Service Helper Tests
"""Check watch summaries, numeric inputs and provider boundaries in the wearables service."""

from __future__ import annotations

import hmac
import json
import time
from datetime import date
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path

import pytest

from fluctara.devices.wearables.garmin import GarminClient
from fluctara.devices.wearables.whoop import WhoopCloudClient
from fluctara.devices.wearables_compat import WearablesCompatibilityService
from fluctara.devices.wearables_compat_bridges import apple_watch
from fluctara.devices.wearables_compat_bridges.apple_watch import _mean, _numeric_sample_value
from fluctara.devices.wearables_compat_bridges.terra import (
    TERRA_SIGNATURE_TOLERANCE_S,
    WebhookConfigurationError,
)
from fluctara.webhooks.replay_store import TERRA_PROCESSED_RETENTION_S
from tests.device_python import device_path_without_engine, run_device_python


@pytest.fixture
def service() -> WearablesCompatibilityService:
    """Return a fresh compatibility service."""
    return WearablesCompatibilityService()


_WATCH_DAY = date(2026, 12, 27)
_WATCH_TIME = "2026-12-27T12:00:00Z"


def _check_watch_averages() -> None:
    """Exercise the session and day summaries using the same pushed samples."""
    for values, expected in (
        ([2.0, 4.0], 3.0),
        ([1e308, 1e308], 1e308),
        ([1e308, 1e308, -1e308, -1e308], 0.0),
        ([1e308, 1.0, -1e308], 0.333),
    ):
        watch = apple_watch.AppleWatchBridge()
        user = "watch-summary"
        device = watch.register_device(user, {"device_id": "companion"})
        session = watch.start_session(user, device["device_id"], "run")
        session_id = session["session_id"]
        assert session["metrics"] == {"heart_rate_avg": None, "hrv_rr_ms_avg": None}
        for kind, field in (("hr", "hr_bpm"), ("rr", "rr_ms")):
            receipt = watch.push_data(
                user, kind, [{field: v, "timestamp": _WATCH_TIME} for v in values]
            )
            assert receipt == {"status": "received", "count": len(values)}
        state = watch.get_session_state(user, session_id)
        summary = watch.daily_summary(user, _WATCH_DAY)
        stopped = watch.stop_session(user, session_id)
        metrics = {"heart_rate_avg": expected, "hrv_rr_ms_avg": expected}
        assert state["metrics"] == stopped["metrics"] == metrics
        assert state["sample_count"] == 2 * len(values)
        assert summary == {
            "valid": True,
            "date": _WATCH_DAY.isoformat(),
            "heart_rate_samples": len(values),
            "hrv_samples": len(values),
            **metrics,
        }
        json.dumps([state, stopped, summary], allow_nan=False)
        watch.purge_subject(user)


class TestModuleLevelHelpers:
    """Module-level numeric helpers."""

    def test_mean_empty_is_zero(self) -> None:
        """The mean of no values is zero."""
        assert _mean([]) == 0.0

    def test_mean_python_fallback(self, tmp_path: Path) -> None:
        """Check public summaries in an installation without the native engine."""
        run_device_python(__file__, pythonpath=device_path_without_engine(tmp_path))

    def test_mean_compiled_engine(self) -> None:
        """Check the same watch sessions with the native engine present."""
        pytest.importorskip("fluctara_engine")
        assert apple_watch._HAS_RUST
        _check_watch_averages()

    @pytest.mark.parametrize("good", ["88", 72, 99.5, "120.5"])
    def test_numeric_sample_value_valid(self, good: str | int | float) -> None:
        """Valid values convert to float."""
        watch = apple_watch.AppleWatchBridge()
        watch.push_data("numeric", "hr", [{"hr_bpm": good, "timestamp": _WATCH_TIME}])
        assert watch.daily_summary("numeric", _WATCH_DAY)["heart_rate_avg"] == float(good)

    @pytest.mark.parametrize("bad", ["abc", None, [1], {"x": 1}])
    def test_numeric_sample_value_bad_raises(self, bad: object) -> None:
        """Non-numeric values raise with the field name."""
        with pytest.raises(ValueError, match="hr_bpm.*must be numeric"):
            _numeric_sample_value(bad, "hr_bpm")

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), "nan", "inf"])
    def test_numeric_sample_value_non_finite_raises(self, bad: object) -> None:
        """Non-finite values raise with the field name."""
        # float() accepts these without raising, so the except guard alone
        # failed open and one NaN sample poisoned the day's aggregates.
        with pytest.raises(ValueError, match="hr_bpm.*must be finite"):
            _numeric_sample_value(bad, "hr_bpm")


class TestClassifierBoundaries:
    """Boundary values of the stress, recovery and readiness classifiers."""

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
        """Stress levels map to their category at each boundary."""
        assert service.garmin_whoop._stress_category(level) == expected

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
        """Recovery scores map to their status at each boundary."""
        assert service.garmin_whoop._recovery_status(score) == expected

    @pytest.mark.parametrize("score", [90.0, 67.0, 50.0, 34.0, 10.0, 0.0])
    def test_readiness_recommendation_never_empty(
        self, service: WearablesCompatibilityService, score: float
    ) -> None:
        """Every score has a recommendation."""
        assert service.garmin_whoop._readiness_recommendation(score)

    def test_readiness_recommendation_low_branch(
        self, service: WearablesCompatibilityService
    ) -> None:
        """A low score recommends rest."""
        assert "rest" in service.garmin_whoop._readiness_recommendation(10.0).lower()


class TestProviderAndDateGuards:
    """Provider and date guards."""

    def test_canonical_apple_data_type(self, service: WearablesCompatibilityService) -> None:
        """Heart-rate and RR aliases map to canonical names."""
        watch = service.apple_watch
        for kind, value in (("hr", 75), ("rr", 800), ("steps", 100)):
            watch.push_data("aliases", kind, [{"timestamp": _WATCH_TIME, "value": value}])
        samples = watch.export_subject("aliases")["apple_samples"]
        assert {name: batch[0]["value"] for name, batch in samples.items()} == {
            "heart_rate": 75,
            "hrv": 800,
            "steps": 100,
        }

    def test_new_wearable_client_supported(self, service: WearablesCompatibilityService) -> None:
        """Each supported provider selects its actual cloud-client implementation."""
        assert isinstance(service.garmin_whoop._new_client("garmin"), GarminClient)
        assert isinstance(service.garmin_whoop._new_client("whoop"), WhoopCloudClient)

    def test_new_wearable_client_unsupported_raises(
        self, service: WearablesCompatibilityService
    ) -> None:
        """An unknown provider client raises."""
        with pytest.raises(ValueError, match="Unsupported wearable provider"):
            service.garmin_whoop._new_client("bogus")

    def test_wearable_scope_string_and_list(self, service: WearablesCompatibilityService) -> None:
        """Provider scopes are available as a string and a list."""
        assert "sleep_data" in service.garmin_whoop._scope_string("garmin")
        assert "read:recovery" in service.garmin_whoop._scope_list("whoop")

    def test_wearable_scope_string_unsupported_raises(
        self, service: WearablesCompatibilityService
    ) -> None:
        """Scopes for an unknown provider raise."""
        with pytest.raises(ValueError, match="Unsupported wearable provider"):
            service.garmin_whoop._scope_string("bogus")

    def test_terra_dates_single_day(self, service: WearablesCompatibilityService) -> None:
        """No end date gives the start day alone."""
        assert service.terra._dates(date(2026, 1, 1), None) == [date(2026, 1, 1)]

    def test_terra_dates_inclusive_range(self, service: WearablesCompatibilityService) -> None:
        """A range includes both ends."""
        days = service.terra._dates(date(2026, 1, 1), date(2026, 1, 3))
        assert days == [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)]

    def test_terra_dates_reversed_raises(self, service: WearablesCompatibilityService) -> None:
        """An end before the start raises."""
        with pytest.raises(ValueError, match="on or after"):
            service.terra._dates(date(2026, 1, 5), date(2026, 1, 1))


class TestTerraSignatureVerification:
    """Terra HMAC signature checks."""

    def test_empty_signature_is_false(self, service: WearablesCompatibilityService) -> None:
        """An empty signature does not verify."""
        assert service.terra._verify_signature("payload", "", "secret") is False

    def test_fresh_header_matches_and_a_later_v1_is_enough(
        self, service: WearablesCompatibilityService
    ) -> None:
        """A fresh ``t,v1`` header matches, including when an earlier ``v1`` does not."""
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        payload, secret, now = '{"type":"auth"}', "s3cr3t", 1_700_000_000.0
        timestamp = str(int(now))
        digest = hmac.new(secret.encode(), f"{timestamp}.{payload}".encode(), sha256).hexdigest()
        header = f"t={timestamp},v0=abcdef,v1=deadbeef,v1={digest}"
        assert service.terra._verify_signature(payload, header, secret, now=now) is True
        assert service.terra._verify_signature(payload, header, secret, now=now) is False

    def test_stale_timestamp_is_false(self, service: WearablesCompatibilityService) -> None:
        """A signature older than five minutes does not verify."""
        payload, secret, now = '{"type":"auth"}', "s3cr3t", 1_700_000_000.0
        timestamp = str(int(now) - 301)
        digest = hmac.new(secret.encode(), f"{timestamp}.{payload}".encode(), sha256).hexdigest()
        assert (
            service.terra._verify_signature(payload, f"t={timestamp},v1={digest}", secret, now=now)
            is False
        )

    def test_wrong_digest_is_false(self, service: WearablesCompatibilityService) -> None:
        """A wrong digest does not verify."""
        assert (
            service.terra._verify_signature("payload", "t=1700000000,v1=deadbeef", "secret")
            is False
        )

    def test_a_non_ascii_v1_is_a_mismatch(self, service: WearablesCompatibilityService) -> None:
        """A 64-character non-ASCII ``v1`` is refused and does not raise."""
        header = "t=1700000000,v1=" + ("é" * 64)
        assert (
            service.terra._verify_signature("payload", header, "secret", now=1_700_000_000.0)
            is False
        )

    def test_clock_ahead_replay_stays_processed_through_the_signed_window(
        self, service: WearablesCompatibilityService
    ) -> None:
        """A sender 200 seconds ahead does not free the key before ``t + 150``."""
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        payload = json.dumps(
            {
                "type": "auth",
                "user": {
                    "user_id": "terra-ahead",
                    "provider": "GARMIN",
                    "reference_id": "ahead-owner",
                },
            }
        )
        secret = "s3cr3t"
        signed_at = 1_700_000_200
        digest = hmac.new(
            secret.encode(),
            f"{signed_at}.{payload}".encode(),
            sha256,
        ).hexdigest()
        header = f"t={signed_at},v1={digest}"
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", secret)
        try:
            first = service.terra.process_webhook(
                payload,
                header,
                may_retain=lambda _owner: True,
                now=float(signed_at - 200),
            )
            assert first["event_type"] == "auth"
            assert len(service.terra._webhooks["terra-ahead"]) == 1
            again = service.terra.process_webhook(
                payload,
                header,
                may_retain=lambda _owner: True,
                now=float(signed_at + 150),
            )
            assert again == {"detail": "already processed", "ok": True, "provider": "terra"}
            assert len(service.terra._webhooks["terra-ahead"]) == 1
        finally:
            monkeypatch.undo()

    def test_the_inclusive_instant_stays_processed_and_the_next_second_is_invalid(
        self, service: WearablesCompatibilityService
    ) -> None:
        """At ``t + 300`` the same delivery is already processed and is not stored again.

        One second later the signature is outside the window and stays invalid. A marker
        that expired at exactly ``t + 300`` would already have been pruned.
        """
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        assert TERRA_PROCESSED_RETENTION_S == TERRA_SIGNATURE_TOLERANCE_S + 1
        payload = json.dumps(
            {
                "type": "auth",
                "user": {
                    "user_id": "terra-boundary",
                    "provider": "GARMIN",
                    "reference_id": "boundary-owner",
                },
            }
        )
        secret = "s3cr3t"
        signed_at = 1_700_000_000
        digest = hmac.new(
            secret.encode(),
            f"{signed_at}.{payload}".encode(),
            sha256,
        ).hexdigest()
        header = f"t={signed_at},v1={digest}"
        calls = {"n": 0}

        def retain(_owner: str) -> bool:
            calls["n"] += 1
            return True

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", secret)
        try:
            first = service.terra.process_webhook(
                payload, header, may_retain=retain, now=float(signed_at)
            )
            assert first["retained"] is True
            boundary = service.terra.process_webhook(
                payload,
                header,
                may_retain=retain,
                now=float(signed_at + TERRA_SIGNATURE_TOLERANCE_S),
            )
            assert boundary == {"detail": "already processed", "ok": True, "provider": "terra"}
            assert len(service.terra._webhooks["terra-boundary"]) == 1
            assert calls["n"] == 1
            with pytest.raises(ValueError, match="Invalid webhook signature"):
                service.terra.process_webhook(
                    payload,
                    header,
                    may_retain=retain,
                    now=float(signed_at + TERRA_SIGNATURE_TOLERANCE_S + 1),
                )
            assert calls["n"] == 1
        finally:
            monkeypatch.undo()

    def test_a_fresh_timestamp_of_the_same_body_is_a_new_delivery(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Two identical Terra bodies with different signed timestamps are both accepted.

        Replaying the first signature is still the already-processed delivery.
        """
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        secret = "s3cr3t"
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", secret)
        payload = '{"type":"ping","fresh":"one"}'
        signed_at = 1_700_000_000
        first = hmac.new(secret.encode(), f"{signed_at}.{payload}".encode(), sha256).hexdigest()
        assert (
            service.terra.process_webhook(
                payload, f"t={signed_at},v1={first}", now=float(signed_at)
            )["event_type"]
            == "ping"
        )
        later = signed_at + 120
        second = hmac.new(secret.encode(), f"{later}.{payload}".encode(), sha256).hexdigest()
        assert (
            service.terra.process_webhook(payload, f"t={later},v1={second}", now=float(later))[
                "event_type"
            ]
            == "ping"
        )
        assert service.terra.process_webhook(
            payload, f"t={signed_at},v1={first}", now=float(signed_at)
        ) == {"detail": "already processed", "ok": True, "provider": "terra"}

    def test_a_terra_timestamp_that_is_not_whole_seconds_is_refused(
        self, service: WearablesCompatibilityService
    ) -> None:
        """A correctly signed ``t`` that is not an integer count of seconds is not a delivery."""
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        payload, secret, timestamp = '{"type":"ping"}', "s3cr3t", "1700000000.5"
        digest = hmac.new(secret.encode(), f"{timestamp}.{payload}".encode(), sha256).hexdigest()
        header = f"t={timestamp},v1={digest}"
        assert (
            service.terra._verify_signature(payload, header, secret, now=1_700_000_000.0) is False
        )
        whole = "1700000000"
        signed = hmac.new(secret.encode(), f"{whole}.{payload}".encode(), sha256).hexdigest()
        assert service.terra._verify_signature(
            payload, f"t={whole},v1={signed}", secret, now=1_700_000_000.0
        )

    def test_an_unfinished_terra_claim_expires_with_the_lease(
        self, service: WearablesCompatibilityService
    ) -> None:
        """A claim that is never finished can be acquired again after the lease."""
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        payload, secret, signed_at = '{"type":"auth"}', "s3cr3t", 1_700_000_000
        digest = hmac.new(secret.encode(), f"{signed_at}.{payload}".encode(), sha256).hexdigest()
        header = f"t={signed_at},v1={digest}"
        assert service.terra._verify_signature(payload, header, secret, now=float(signed_at))
        assert (
            service.terra._verify_signature(payload, header, secret, now=float(signed_at + 10))
            is False
        )
        assert service.terra._verify_signature(payload, header, secret, now=float(signed_at + 31))

    def test_a_failed_process_releases_the_claim(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A processing error frees the signed delivery so the retry can succeed."""
        from fluctara.devices.wearables_compat_bridges.terra import reset_terra_replay_cache

        reset_terra_replay_cache()
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", "s3cr3t")
        payload = '{"type":"daily","user":{"user_id":"terra-1","reference_id":"owner-1"}}'
        timestamp = str(int(time.time()))
        link = payload.replace('"daily"', '"auth"')
        link_digest = hmac.new(b"s3cr3t", f"{timestamp}.{link}".encode(), sha256).hexdigest()
        service.terra.process_webhook(link, f"t={timestamp},v1={link_digest}")
        digest = hmac.new(b"s3cr3t", f"{timestamp}.{payload}".encode(), sha256).hexdigest()
        header = f"t={timestamp},v1={digest}"
        calls = {"n": 0}

        def flaky(_owner: str) -> bool:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("down")
            return False

        with pytest.raises(RuntimeError, match="down"):
            service.terra.process_webhook(payload, header, may_retain=flaky)
        assert (
            service.terra.process_webhook(payload, header, may_retain=flaky)["event_type"]
            == "daily"
        )
        assert service.terra.process_webhook(payload, header, may_retain=flaky) == {
            "detail": "already processed",
            "ok": True,
            "provider": "terra",
        }
        assert calls["n"] == 2


class TestTerraWebhookFailClosed:
    """The webhook processor refuses an unverifiable payload rather than trusting it."""

    SECRET = "unit-terra-secret"

    def test_missing_secret_raises_configuration_error(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A webhook without a configured secret raises a configuration error."""
        monkeypatch.delenv("FLUCTARA_TERRA_SIGNING_SECRET", raising=False)
        with pytest.raises(WebhookConfigurationError, match="signing secret is not configured"):
            service.terra.process_webhook('{"type":"ping"}', "any-signature")

    def test_bad_signature_raises_value_error(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A webhook with a wrong signature raises ValueError."""
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", self.SECRET)
        with pytest.raises(ValueError, match="Invalid webhook signature"):
            service.terra.process_webhook('{"type":"ping"}', "wrong")

    def test_valid_signature_is_processed(
        self, service: WearablesCompatibilityService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A correctly signed webhook is processed.

        Terra's guide signs ``t=<unix seconds>,v1=<hex>`` over ``t`` + ``.`` +
        the raw body (https://docs.tryterra.co/destinations/webhooks.md,
        Manual verification). A raw HMAC of the body alone is not that format.
        """
        monkeypatch.setenv("FLUCTARA_TERRA_SIGNING_SECRET", self.SECRET)
        payload = '{"type":"ping"}'
        timestamp = str(int(time.time()))
        digest = hmac.new(
            self.SECRET.encode(),
            f"{timestamp}.{payload}".encode(),
            sha256,
        ).hexdigest()
        result = service.terra.process_webhook(payload, f"t={timestamp},v1={digest}")
        assert result["event_type"] == "ping"


if __name__ == "__main__":
    assert find_spec("fluctara_engine") is None
    assert not apple_watch._HAS_RUST
    _check_watch_averages()
