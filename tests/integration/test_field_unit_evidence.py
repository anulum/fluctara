# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence for API fields without a fixed unit
"""Show through the API why a numeric field states no unit.

The unit registry marks a field ``relative`` when only the ratio of the supplied values counts,
and ``uninterpreted`` when the service never calculates with the value. Every field so marked
needs a case here, so neither status can hide a unit that was never looked up.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterator
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.api.field_units import field_units
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.compat_memory_erasure import erase_compat_memory_data
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

EFFECTIVENESS = "fluctara__api__v1__effectiveness_compat__BaselineRequest"
CLOSED_LOOP = "fluctara__api__v1__closedloopcompat__BiometricInput"
XR_AUDIO = "fluctara__api__v1__xrcompat__SpatialAudioRequest"


SignIn = Callable[[], tuple[TestClient, str]]


@pytest.fixture(scope="module")
def sign_in(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SignIn]:
    """Return a function that signs a new user in to one application with its own databases."""
    folder = tmp_path_factory.mktemp("units")
    numbers = itertools.count()
    signed_in: list[str] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FLUCTARA_DB_PATH", str(folder / "fluctara.db"))
        patch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(folder / "rights.db"))
        reset_rights_store()
        application = create_app()

        def new_user() -> tuple[TestClient, str]:
            user_id = f"unit-user-{next(numbers)}"
            signed_in.append(user_id)
            for purpose in ("PUR-BIOMETRIC", "PUR-PERSONALISE"):
                get_rights_store().record_grant(
                    user_id,
                    purpose,
                    notice_version_for(purpose),
                    granted=True,
                    decision_code="test.granted",
                )
            token = create_token(user_id, _AUTH_SECRET)
            return TestClient(application, headers={"Authorization": f"Bearer {token}"}), user_id

        yield new_user
        # Later modules in the same process count the sessions that are still running.
        for user_id in signed_in:
            erase_compat_memory_data(user_id)
    reset_rights_store()


def _eeg() -> list[float]:
    """Return 16 s of a 10 Hz rhythm with theta-modulated gamma and noise, at 256 Hz."""
    t = np.arange(4096) / 256.0
    theta = np.sin(2 * math.pi * 6 * t)
    signal = 20 * np.sin(2 * math.pi * 10 * t) + 8 * theta
    signal += 4 * (1 + theta) * np.sin(2 * math.pi * 40 * t)
    noise: list[float] = (signal + np.random.default_rng(3).normal(0, 2, t.size)).tolist()
    return noise


def _pulse() -> list[float]:
    """Return a pulse wave 330 ms after beats at 0.5 s and 1.5 s, at 1000 Hz."""
    t = np.arange(2500) / 1000.0
    first, second = (np.exp(-((t - beat - 0.33) ** 2) / 0.005) for beat in (0.5, 1.5))
    wave: list[float] = (first + second).tolist()
    return wave


def _breath(phase: float) -> list[float]:
    """Return 20 s of a 0.25 Hz breathing band, at 20 Hz."""
    wave: list[float] = np.sin(2 * math.pi * 0.25 * np.arange(400) / 20.0 + phase).tolist()
    return wave


OPTICAL: dict[str, Any] = {
    "wavelengths_nm": [760.0, 850.0],
    "intensities": [[1.0, 1.0], [1.01, 0.99], [0.98, 1.02], [1.03, 1.01], [0.97, 1.02]],
    "baseline_intensities": [1.0, 1.0],
}

RELATIVE: dict[str, tuple[str, str, dict[str, Any], tuple[str, ...]]] = {
    "coherence": (
        "CoherenceRequest",
        "/api/v1/biometrics/coherence",
        {"hrv_signal": _breath(0.0)[:256], "eeg_signal": _eeg()[:256]},
        ("hrv_signal", "eeg_signal"),
    ),
    "breathing bands": (
        "DualRipRequest",
        "/api/v1/ans/cardiorespiratory/rip",
        {"thoracic": _breath(1.0), "abdominal": _breath(0.0), "sampling_rate_hz": 20.0},
        ("thoracic", "abdominal"),
    ),
    "pulse arrival": (
        "ScgPttRequest",
        "/api/v1/ans/cardiorespiratory/scg-ptt",
        {"ecg_r_peak_times_s": [0.5, 1.5], "sampling_rate_hz": 1000.0, "ppg_signal": _pulse()},
        ("ppg_signal",),
    ),
    "alpha frequency": (
        "IAFFromEEGRequest",
        "/api/v1/protocols/iaf/from-eeg",
        {"signal": _eeg(), "sample_rate": 256.0},
        ("signal",),
    ),
    "passport alpha frequency": (
        "EegIafRequest",
        "/api/v1/calibration/passport/iaf-from-eeg",
        {"signal": _eeg(), "sample_rate": 256.0},
        ("signal",),
    ),
    "haemodynamics": (
        "HemodynamicsRequest",
        "/api/v1/fnirs/analyze/hemodynamics",
        {"raw_intensities": [0.9, 1.1], "baseline_intensities": [1.0, 1.0]},
        ("raw_intensities", "baseline_intensities"),
    ),
    "optical signal quality": (
        "SignalQualityRequest",
        "/api/v1/fnirs/analyze/signal-quality",
        {"raw_data": [1.0 + 0.07 * math.sin(i / 3) for i in range(60)], "sampling_rate": 10.0},
        ("raw_data",),
    ),
    "optical concentrations": (
        "MbllRequest",
        "/api/v1/optical/mbll",
        OPTICAL,
        ("intensities", "baseline_intensities"),
    ),
    "short-separation regressors": (
        "MbllRequest",
        "/api/v1/optical/mbll",
        {
            **OPTICAL,
            "short_hbo2_channels": [[0.1, 0.3, -0.2, 0.4, -0.3]],
            "short_hbr_channels": [[0.2, -0.1, 0.1, 0.3, -0.2]],
        },
        ("short_hbo2_channels", "short_hbr_channels"),
    ),
}
"""Owner schema, path, request body and the fields scaled together."""

ON_THE_CALLERS_SCALE = {"weighted_rip_sum"}
"""Results that return the supplied signal itself, so they scale with it."""


def _scaled(value: Any, factor: float) -> Any:
    """Multiply a number or a nested list of numbers."""
    if isinstance(value, list):
        return [_scaled(item, factor) for item in value]
    return value * factor


def _assert_same(first: Any, second: Any, factor: float, where: str = "") -> None:
    """Compare two answers, allowing rounding and the results on the caller's scale."""
    if isinstance(first, dict):
        assert first.keys() == second.keys(), where
        for key, value in first.items():
            if key in ON_THE_CALLERS_SCALE:
                assert second[key] == pytest.approx(_scaled(value, factor), rel=1e-9, abs=1e-12)
            elif key not in VOLATILE:
                _assert_same(value, second[key], factor, f"{where}.{key}")
    elif isinstance(first, list):
        assert len(first) == len(second), where
        for index, (left, right) in enumerate(zip(first, second, strict=True)):
            _assert_same(left, right, factor, f"{where}[{index}]")
    elif isinstance(first, float):
        assert second == pytest.approx(first, rel=1e-6, abs=1e-9), where
    else:
        assert first == second, where


VOLATILE = {
    "user_id",
    "session_id",
    "id",
    "plugin_id",
    "developer_id",
    "slug",
    "timestamp",
    "created_at",
    "updated_at",
    "published_at",
    "started_at",
    "measured_at",
    "recorded_at",
    "source_record_id",
    "passport_sha256",
    "play_count",
}
"""Identities, clock readings, counters and digests, which differ between two equal requests."""


@pytest.mark.parametrize("case", RELATIVE)
@pytest.mark.parametrize("factor", [1e3, 1e-3])
def test_a_relative_field_has_no_fixed_unit(sign_in: SignIn, case: str, factor: float) -> None:
    """The same recording on another linear scale gives the same results."""
    _, path, body, fields = RELATIVE[case]
    answer = sign_in()[0].post(path, json=body)
    assert answer.status_code == 200, answer.text
    other_scale = body | {name: _scaled(body[name], factor) for name in fields}
    rescaled = sign_in()[0].post(path, json=other_scale)
    assert rescaled.status_code == 200, rescaled.text
    _assert_same(answer.json(), rescaled.json(), factor)


def _effectiveness(client: TestClient, user_id: str, baseline: dict[str, float]) -> dict[str, Any]:
    """Store a baseline and score a session whose alpha power is twice 12.5 of its unit."""
    stored = client.post("/api/v2/effectiveness/baseline", json={"user_id": user_id, **baseline})
    assert stored.status_code == 200, stored.text
    scale = baseline.get("alpha_power", 12.5) / 12.5
    scored = client.post(
        "/api/v2/effectiveness/calculate",
        json={
            "session_id": "s",
            "user_id": user_id,
            "measurements": [{"alpha_power": 25.0 * scale, "entrainment_ratio": 0.8}] * 2,
            "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
        },
    )
    assert scored.status_code == 200, scored.text
    metrics: dict[str, Any] = scored.json()["metrics"]
    return metrics


@pytest.mark.parametrize("alpha_power", [12.5, 12.5e3, 12.5e-3])
def test_the_alpha_baseline_is_a_ratio(sign_in: SignIn, alpha_power: float) -> None:
    """The change of alpha power is a ratio, so baseline and session need only one common unit."""
    metrics = _effectiveness(*sign_in(), {"alpha_power": alpha_power})
    assert metrics["relaxation_depth"]["change_percent"] == pytest.approx(100.0)


def test_entrainment_is_not_compared_with_a_band_power(sign_in: SignIn) -> None:
    """A baseline holds no entrainment ratio, so the metric states no baseline and no change."""
    metrics = _effectiveness(*sign_in(), {"gamma_power": 40.0})
    entrainment = metrics["entrainment_quality"]
    assert entrainment["current_value"] == pytest.approx(80.0)
    assert (entrainment["baseline_value"], entrainment["change_percent"]) == (None, None)


Exchange = Callable[[TestClient, str, float], list[Any]]


def _post(path: str, body: dict[str, Any], field: str, *then: str, status: int = 200) -> Exchange:
    """Send one request with the field set, then read the listed paths."""

    def exchange(client: TestClient, user_id: str, value: float) -> list[Any]:
        del user_id
        answer = client.post(path, json={**body, field: value})
        assert answer.status_code == status, answer.text
        return [answer.json(), *(client.get(other).json() for other in then)]

    return exchange


def _in_session(create: str, body: dict[str, Any], path: str, payload: Any) -> Exchange:
    """Open a session, send the payload to it and return the answer."""

    def exchange(client: TestClient, user_id: str, value: float) -> list[Any]:
        del user_id
        session = client.post(create, json=body)
        assert session.status_code == 200, session.text
        answer = client.post(path.format(session.json()["session_id"]), json=payload(value))
        assert answer.status_code == 200, answer.text
        return [answer.json()]

    return exchange


def _webxr(kind: str, payload: Any) -> Exchange:
    """Send one tracking sample to a new WebXR session."""
    body = {"environment": "calm_room", "mode": "immersive_vr"}
    return _in_session(
        "/api/v3/webxr/session/create", body, "/api/v3/webxr/session/{}/" + kind, payload
    )


def _recording(field: str) -> Exchange:
    """Store one recording sample and read the recording and its summary back."""

    def exchange(client: TestClient, user_id: str, value: float) -> list[Any]:
        del user_id
        path = f"/api/v1/sessions/{client.post('/api/v1/sessions', json={}).json()['id']}/recording"
        stored = client.post(path, json={"samples": [{"t_s": 1.0, field: value}]})
        assert stored.status_code == 200, stored.text
        return [stored.json(), client.get(path).json(), client.get(f"{path}/summary").json()]

    return exchange


def _plugin(client: TestClient, user_id: str, value: float) -> list[Any]:
    """Publish a plugin at a price and read it back."""
    base = "/api/v3/marketplace"
    developer = client.post(f"{base}/developers", json={"display_name": "Alice"}).json()["id"]
    body = {
        "name": "Waves",
        "slug": f"waves-{user_id}",
        "developer_id": developer,
        "category": "visualization",
        "pricing": "one_time",
        "price": value,
    }
    published = client.post(f"{base}/plugins", json=body)
    assert published.status_code == 200, published.text
    return [published.json(), client.get(f"{base}/plugins/{published.json()['id']}").json()]


def _scan(client: TestClient, user_id: str, value: float) -> list[Any]:
    """Correlate three readings that carry their own time."""
    del user_id
    samples = [
        {"kp_index": kp, "rmssd_ms": rmssd, "timestamp": value * step}
        for step, (kp, rmssd) in enumerate([(1.0, 60.0), (4.0, 45.0), (7.0, 41.0)])
    ]
    answer = client.post("/api/v1/hrv/scan", json={"samples": samples})
    assert answer.status_code == 200, answer.text
    return [answer.json()]


def _baseline(field: str) -> Exchange:
    """Score a session against a baseline with the field set."""

    def exchange(client: TestClient, user_id: str, value: float) -> list[Any]:
        return [_effectiveness(client, user_id, {field: value})]

    return exchange


def _polling(client: TestClient, user_id: str, value: float) -> list[Any]:
    """Ask for sensor polling, which is refused before the interval counts."""
    del user_id
    answer = client.post(f"/api/v2/dexcom/polling/start?interval={value:.0f}")
    assert answer.status_code == 501, answer.text
    return [answer.json()]


UNINTERPRETED: dict[str, Exchange] = {
    "ApolloRecommendRequest.hrv": _post(
        "/api/v1/apollo/recommend", {"state": "tired", "time_of_day": "morning"}, "hrv"
    ),
    "GeometryCalculationRequest.time_offset": _post(
        "/api/v1/vibrana/geometry/calculate", {"pattern": "flower_of_life"}, "time_offset"
    ),
    "HRVPairInput.timestamp": _scan,
    "HRVUpdate.timestamp": _in_session(
        "/api/v2/breath-pacer/session/start",
        {},
        "/api/v2/breath-pacer/session/{}/hrv",
        lambda value: {"rr_intervals": [800.0, 820.0, 790.0, 810.0], "timestamp": value},
    ),
    "PoseSample.position": _webxr(
        "pose", lambda value: {"position": [value] * 3, "orientation": [0.0, 0.0, 0.0, 1.0]}
    ),
    "PoseSample.timestamp": _webxr(
        "pose",
        lambda value: {
            "position": [0.0] * 3,
            "orientation": [0.0, 0.0, 0.0, 1.0],
            "timestamp": value,
        },
    ),
    "HandSample.joints": _webxr("hand", lambda value: {"hand": "left", "joints": [[value] * 3]}),
    "HandSample.timestamp": _webxr("hand", lambda value: {"hand": "left", "timestamp": value}),
    "EyeSample.gaze_origin": _webxr(
        "eye", lambda value: {"gaze_origin": [value] * 3, "gaze_direction": [0.0, 0.0, 1.0]}
    ),
    "EyeSample.timestamp": _webxr(
        "eye",
        lambda value: {
            "gaze_origin": [0.0] * 3,
            "gaze_direction": [0.0, 0.0, 1.0],
            "timestamp": value,
        },
    ),
    "BiometricSample.timestamp": _webxr(
        "biometrics", lambda value: {"heart_rate": 60.0, "timestamp": value}
    ),
    f"{XR_AUDIO}.distance": _in_session(
        "/api/v3/xr/session/start",
        {},
        "/api/v3/xr/session/{}/spatial-audio",
        lambda value: {"distance": value},
    ),
    "POST /api/v2/dexcom/polling/start.interval": _polling,
    "PlayRecordRequest.duration_listened": _post(
        "/api/v3/content/play", {"content_id": "sleep_deep_01"}, "duration_listened"
    ),
    "PublishPluginRequest.price": _plugin,
    "SessionLearnRequest.duration": _post(
        "/api/v1/advancedai/learn/session",
        {"goal": "focus", "protocol": "alpha", "effectiveness": 0.5},
        "duration",
        "/api/v1/advancedai/learn/patterns",
    ),
    "SessionOutcomeRequest.duration": lambda client, user_id, value: _post(
        "/api/v3/advanced-ai/learn/session",
        {"user_id": user_id, "goal": "focus", "protocol": "alpha", "effectiveness": 50.0},
        "duration",
    )(client, user_id, value),
    **{
        f"RecordingSampleRequest.eeg_{band}": _recording(f"eeg_{band}")
        for band in ("alpha", "beta", "delta", "gamma", "theta")
    },
    **{
        f"{CLOSED_LOOP}.{name}": _post(
            "/api/v2/closedloop/ingest", {"heart_rate": 60.0}, name, "/api/v2/closedloop/status"
        )
        for name in ("blood_glucose", "eda", "temperature")
    },
    **{
        f"{EFFECTIVENESS}.{band}_power": _baseline(f"{band}_power")
        for band in ("beta", "gamma", "theta")
    },
}


def _without(answer: Any, field: str) -> Any:
    """Drop the field's own echo, and what differs between two equal requests."""
    if isinstance(answer, dict):
        return {
            key: _without(value, field)
            for key, value in answer.items()
            if key != field and key not in VOLATILE
        }
    return [_without(item, field) for item in answer] if isinstance(answer, list) else answer


@pytest.mark.parametrize("key", UNINTERPRETED)
def test_an_uninterpreted_field_changes_nothing_but_its_echo(sign_in: SignIn, key: str) -> None:
    """Two far-apart values give the same answer apart from the returned value itself."""
    field = key.rpartition(".")[2]
    answers = []
    for value in (61.0, 97.0):
        sent = int(value) if field.startswith("duration") else value
        answers.append(_without(UNINTERPRETED[key](*sign_in(), sent), field))
    assert answers[0] == answers[1]


def test_every_field_without_a_fixed_unit_has_evidence() -> None:
    """The registry lists exactly the fields whose status is shown above."""
    units = field_units()
    shown = {f"{owner}.{name}" for owner, _, _, names in RELATIVE.values() for name in names}
    assert units.relative == shown | {f"{EFFECTIVENESS}.alpha_power"}
    assert units.uninterpreted == set(UNINTERPRETED)
