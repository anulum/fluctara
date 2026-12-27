# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Body-Dict Numeric Casts Are 400
"""A non-numeric value inside a ``dict[str, Any]`` body field is a 400, never a 500.

Three standalone-compat routes accept a free-form ``dict[str, Any]`` body field
whose values Pydantic does not coerce, then feed those values to ``float()`` /
``int()``:

* ``POST /api/v3/ai/protocol/optimize`` — ``current_protocol`` -> ``_optimise_protocol``
* ``POST /api/v2/gamma/safety-check`` and ``/session/start`` — ``custom_config``
  merged verbatim -> ``float(config[...])`` / ``min(60, config["duration_min"])``
* ``POST /api/v2/effectiveness/calculate`` — ``measurements`` / ``session_data``
  -> ``_aggregate_measurements``

A non-numeric value on a consumed key used to raise ``ValueError``/``TypeError``
and surface as a 500. Each route now answers a clean 400 with a descriptive
detail, while every valid value (including a numeric string) still returns 200.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from httpx2 import Response

import fluctara.api.v1.gamma_compat as gamma_module
from fluctara.api.v1.aicompat import _protocol_number
from fluctara.api.v1.effectiveness_compat import _client_float, _client_int
from fluctara.api.v1.gamma_compat import _coerce_numeric_config
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from tests.effectiveness_accounts import isolated_scores


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Create the client that submits protocol and session numbers."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('numeric_user', _AUTH_SECRET)}"
    return c


@pytest.fixture
def numeric_history() -> Iterator[None]:
    """Isolate the signed-in caller's gamma session and effectiveness history."""
    with isolated_scores("numeric_user", clear_sessions=(gamma_module.erase_user_data,)):
        yield


@pytest.fixture
def numeric_consent(grant_biometrics: Callable[[str], None]) -> None:
    """Allow the signed-in account to submit protocol and measurement values."""
    grant_biometrics("numeric_user")


def _assert_400(resp: Response, needle: str) -> None:
    assert resp.status_code == 400
    body = resp.json()
    assert isinstance(body, dict)
    assert needle in body["detail"]


# ---------------------------------------------------------------------------
# aicompat POST /api/v3/ai/protocol/optimize  (current_protocol: dict[str, Any])
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("numeric_consent")
class TestAiProtocolOptimise:
    """Protocol overrides accept numeric values for recognised fields."""

    URL = "/api/v3/ai/protocol/optimize"
    _BASE = {"goal": "focus", "current_biometrics": {}}

    @pytest.mark.parametrize("bad", ["abc", "", [1, 2], None, {"nested": 1}])
    def test_non_numeric_on_real_key_is_400(self, client: TestClient, bad: object) -> None:
        """Identify the invalid volume in the response."""
        resp = client.post(self.URL, json={**self._BASE, "current_protocol": {"volume": bad}})
        _assert_400(resp, "current_protocol['volume'] must be numeric")

    def test_non_numeric_on_beat_frequency_is_400(self, client: TestClient) -> None:
        """Name the beat frequency when the caller sends a word."""
        resp = client.post(
            self.URL, json={**self._BASE, "current_protocol": {"beat_frequency": "fast"}}
        )
        _assert_400(resp, "current_protocol['beat_frequency'] must be numeric")

    def test_junk_on_unknown_key_is_ignored(self, client: TestClient) -> None:
        """Ignore fields the optimiser never reads."""
        # An unknown key is never looked up by the default-protocol iteration.
        resp = client.post(self.URL, json={**self._BASE, "current_protocol": {"not_a_key": "abc"}})
        assert resp.status_code == 200

    def test_numeric_string_is_coerced(self, client: TestClient) -> None:
        """Apply the volume adjustment to a value supplied as text."""
        resp = client.post(self.URL, json={**self._BASE, "current_protocol": {"volume": "0.9"}})
        assert resp.status_code == 200
        assert resp.json()["optimized_protocol"]["volume"] == pytest.approx(0.78)

    def test_valid_numeric_override_is_200(self, client: TestClient) -> None:
        """Report the changes made to a numeric protocol override."""
        resp = client.post(
            self.URL,
            json={**self._BASE, "current_protocol": {"volume": 0.9, "beat_frequency": 12.0}},
        )
        assert resp.status_code == 200
        assert resp.json()["changes"]  # a change list was produced


# ---------------------------------------------------------------------------
# gamma_compat POST /api/v2/gamma/{safety-check,session/start}  (custom_config)
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("numeric_history")
class TestGammaCustomConfig:
    """Both gamma safety checks and session starts validate custom settings."""

    SAFETY = "/api/v2/gamma/safety-check"
    START = "/api/v2/gamma/session/start"

    @pytest.mark.parametrize("bad", ["abc", [1, 2], None])
    def test_safety_bad_frequency_is_400(self, client: TestClient, bad: object) -> None:
        """Reject a non-numeric frequency during the safety check."""
        resp = client.post(self.SAFETY, json={"custom_config": {"frequency_hz": bad}})
        _assert_400(resp, "custom_config['frequency_hz'] must be numeric")

    def test_safety_bad_duration_min_is_400(self, client: TestClient) -> None:
        """Reject an invalid session duration before applying its limit."""
        resp = client.post(self.SAFETY, json={"custom_config": {"duration_min": "soon"}})
        _assert_400(resp, "custom_config['duration_min'] must be numeric")

    def test_start_bad_carrier_frequency_is_400(self, client: TestClient) -> None:
        """Refuse a session whose carrier frequency cannot be read."""
        resp = client.post(self.START, json={"custom_config": {"carrier_frequency": "loud"}})
        _assert_400(resp, "custom_config['carrier_frequency'] must be numeric")

    def test_start_bad_modulation_depth_is_400(self, client: TestClient) -> None:
        """Refuse a session whose modulation depth cannot be read."""
        resp = client.post(self.START, json={"custom_config": {"modulation_depth": [0.8]}})
        _assert_400(resp, "custom_config['modulation_depth'] must be numeric")

    def test_safety_no_config_uses_defaults(self, client: TestClient) -> None:
        """Check the default settings when no overrides are supplied."""
        resp = client.post(self.SAFETY, json={})
        assert resp.status_code == 200
        assert resp.json()["recommended_max_duration_minutes"] == 60

    def test_safety_numeric_string_duration_kept_integer(self, client: TestClient) -> None:
        """Keep a whole number of minutes integral after parsing text."""
        # A numeric string coerces; an integral value keeps its int type so the
        # echoed minutes stay an int, not "30.0".
        resp = client.post(self.SAFETY, json={"custom_config": {"duration_min": "30"}})
        assert resp.status_code == 200
        value = resp.json()["recommended_max_duration_minutes"]
        assert value == 30
        assert isinstance(value, int)

    def test_safety_fractional_duration_kept_float(self, client: TestClient) -> None:
        """Preserve fractions of a minute during the safety check."""
        resp = client.post(self.SAFETY, json={"custom_config": {"duration_min": "30.5"}})
        assert resp.status_code == 200
        assert resp.json()["recommended_max_duration_minutes"] == pytest.approx(30.5)

    def test_start_valid_custom_config_is_200(self, client: TestClient) -> None:
        """Start a gamma session with valid custom settings."""
        resp = client.post(
            self.START,
            json={"custom_config": {"frequency_hz": 40.0, "carrier_frequency": 250.0}},
        )
        assert resp.status_code == 200
        assert resp.json()["config"]["frequency_hz"] == pytest.approx(40.0)


# ---------------------------------------------------------------------------
# effectiveness_compat POST /api/v2/effectiveness/calculate
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("numeric_consent", "numeric_history")
class TestEffectivenessCalculate:
    """Effectiveness scoring validates the numeric inputs it consumes."""

    URL = "/api/v2/effectiveness/calculate"
    _BASE = {"session_id": "s1", "user_id": "numeric_user", "goal": "focus"}

    def test_bad_measurement_value_is_400(self, client: TestClient) -> None:
        """Identify a non-numeric entrainment ratio in the measurements."""
        resp = client.post(
            self.URL, json={**self._BASE, "measurements": [{"entrainment_ratio": "abc"}]}
        )
        _assert_400(resp, "measurements[].entrainment_ratio must be numeric")

    @pytest.mark.parametrize(
        ("field", "needle"),
        [
            ("duration_s", "session_data['duration_s'] must be numeric"),
            ("duration_minutes", "session_data['duration_minutes'] must be numeric"),
            ("target_duration_s", "session_data['target_duration_s'] must be numeric"),
        ],
    )
    def test_bad_session_data_float_is_400(
        self, client: TestClient, field: str, needle: str
    ) -> None:
        """Report the exact duration field that could not be read."""
        resp = client.post(self.URL, json={**self._BASE, "session_data": {field: "later"}})
        _assert_400(resp, needle)

    def test_bad_pause_count_is_400(self, client: TestClient) -> None:
        """Require a numeric count of pauses."""
        resp = client.post(self.URL, json={**self._BASE, "session_data": {"pause_count": "many"}})
        _assert_400(resp, "session_data['pause_count'] must be an integer")

    def test_valid_empty_is_200(self, client: TestClient) -> None:
        """Allow a score request without optional measurements."""
        resp = client.post(self.URL, json={**self._BASE})
        assert resp.status_code == 200
        assert resp.json()["session_id"] == "s1"

    def test_valid_populated_is_200(self, client: TestClient) -> None:
        """Accept measurements and session details together."""
        resp = client.post(
            self.URL,
            json={
                **self._BASE,
                "measurements": [{"entrainment_ratio": 0.8, "hrv_rmssd": 42.0}],
                "session_data": {
                    "duration_minutes": 5,
                    "target_duration_s": 600,
                    "pause_count": 1,
                },
            },
        )
        assert resp.status_code == 200
        assert 0.0 <= resp.json()["overall_score"] <= 100.0


# ---------------------------------------------------------------------------
# The coercion helpers directly, for both branches without an HTTP round-trip.
# ---------------------------------------------------------------------------


class TestNumericHelpers:
    """Conversions preserve integral counts and identify invalid fields."""

    def test_protocol_number_missing_key_returns_default(self) -> None:
        """Use the supplied fallback when the field is absent."""
        assert _protocol_number({}, "volume", 0.5) == 0.5

    def test_protocol_number_valid_coerces(self) -> None:
        """Convert a valid protocol value to a number."""
        assert _protocol_number({"volume": "0.9"}, "volume", 0.5) == pytest.approx(0.9)

    def test_protocol_number_bad_raises_400(self) -> None:
        """Report a conversion failure as HTTP 400."""
        with pytest.raises(HTTPException) as exc:
            _protocol_number({"volume": "x"}, "volume", 0.5)
        assert exc.value.status_code == 400

    def test_coerce_numeric_config_coerces_floats_in_place(self) -> None:
        """Update numeric configuration fields in place."""
        config = {"frequency_hz": "40", "carrier_frequency": 250, "modulation_depth": "0.8"}
        _coerce_numeric_config(config)
        assert config["frequency_hz"] == pytest.approx(40.0)
        assert config["modulation_depth"] == pytest.approx(0.8)

    def test_coerce_numeric_config_keeps_int_duration(self) -> None:
        """Keep an integer duration integral."""
        config = {"duration_min": 45}  # already numeric -> untouched
        _coerce_numeric_config(config)
        assert config["duration_min"] == 45
        assert isinstance(config["duration_min"], int)

    def test_coerce_numeric_config_string_integral_duration_becomes_int(self) -> None:
        """Parse whole minutes in a string as an integer."""
        config: dict[str, object] = {"duration_min": "45"}
        _coerce_numeric_config(config)
        assert config["duration_min"] == 45
        assert isinstance(config["duration_min"], int)

    def test_coerce_numeric_config_string_fractional_duration_becomes_float(self) -> None:
        """Preserve fractional minutes in a string."""
        config = {"duration_min": "45.5"}
        _coerce_numeric_config(config)
        assert config["duration_min"] == pytest.approx(45.5)

    def test_coerce_numeric_config_bad_duration_raises_400(self) -> None:
        """Reject a duration that cannot be parsed."""
        with pytest.raises(HTTPException) as exc:
            _coerce_numeric_config({"duration_min": None})
        assert exc.value.status_code == 400

    def test_coerce_numeric_config_empty_is_noop(self) -> None:
        """Leave an empty configuration unchanged."""
        config: dict[str, object] = {}
        _coerce_numeric_config(config)
        assert config == {}

    def test_client_float_valid(self) -> None:
        """Read a client-supplied number as a float."""
        assert _client_float("3.5", "x") == pytest.approx(3.5)

    def test_client_float_bad_raises_400(self) -> None:
        """Reject invalid floating-point input with HTTP 400."""
        with pytest.raises(HTTPException) as exc:
            _client_float("nope", "x")
        assert exc.value.status_code == 400

    def test_client_int_valid(self) -> None:
        """Read an integral client value as a count."""
        assert _client_int("7", "x") == 7

    def test_client_int_bad_raises_400(self) -> None:
        """Reject an invalid count with HTTP 400."""
        with pytest.raises(HTTPException) as exc:
            _client_int("7.5", "x")
        assert exc.value.status_code == 400
