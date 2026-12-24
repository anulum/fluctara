# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — fNIRS Reference-Surface Route Contract Tests
"""End-to-end contract tests for the stateless surface of ``/api/v1/fnirs``.

The per-user owner confinement of devices, sessions and trainings (owner bound
from the token; every by-id read/mutation and listing is 404 for a foreigner)
lives in ``tests/integration/test_fnirs_authz.py``, which also pins the shared
hemodynamics/activation calculators, ``fusion/analyze``, ``mapping/activation``
(POST) and the protocols/regions/info/device-supported catalogues. This file pins
the *residual* stateless surface that file leaves uncovered (no mocks; the
analysis/mapping routes run the real ``FNIRSSuite`` analyzer/mapper, which hold
no per-user state): the signal-quality and laterality calculators (POST + the
frontend GET aliases), the activation/hemodynamics GET aliases,
``fusion/validate``, the wavelengths/status catalogues, the plural
``devices/supported`` alias, ``protocols/{id}`` (+ 404), the heatmap builder
(POST + GET alias), and the auth contract (non-exempt prefix -> 401 anonymous).

Devices, sessions and trainings are ORM-backed (engine ``"fnirs"``); their
owner-confined lifecycle and restart survival are pinned in
``test_fnirs_authz.py`` and ``test_fnirs_persistence.py``. The stateless
routes here serve a single database-less suite, so no per-test reset is needed.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/fnirs"

_app = create_app()


def _as(user_id: str = "fn-user") -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestSignalQualityAndLaterality:
    def test_signal_quality_of_a_flat_signal_is_excellent(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("fn-user")
        cm = _as()
        body = cm.post(
            f"{_BASE}/analyze/signal-quality",
            json={"raw_data": [1.0] * 100, "sampling_rate": 10.0},
        ).json()
        # A perfectly flat signal has zero coefficient of variation.
        assert body == {"quality": "excellent"}
        for bad_rate in (0.0, -10.0):
            assert (
                cm.post(
                    f"{_BASE}/analyze/signal-quality",
                    json={"raw_data": [1.0] * 10, "sampling_rate": bad_rate},
                ).status_code
                == 422
            )

    def test_signal_quality_frontend_alias(self) -> None:
        body = _as().get(f"{_BASE}/analyze/signal-quality").json()
        assert body["quality"] == "excellent"

    def test_laterality_left_dominant(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("fn-user")
        body = _as().post(f"{_BASE}/analyze/laterality", json={"left": 2.0, "right": 1.0}).json()
        assert body["laterality_index"] == 0.3333
        assert body["dominant"] == "left"

    def test_laterality_frontend_alias_is_bilateral(self) -> None:
        # left 0.6 / right 0.4 -> LI 0.2, at the boundary -> bilateral.
        body = _as().get(f"{_BASE}/analyze/laterality").json()
        assert body["laterality_index"] == 0.2
        assert body["dominant"] == "bilateral"


class TestActivationAndHemodynamicsAliases:
    def test_activation_frontend_alias_activated(self) -> None:
        body = _as().get(f"{_BASE}/analyze/activation").json()
        # baseline 1.0 -> current 1.5 gives z = 5.0 > threshold 2.0.
        assert body["activated"] is True
        assert body["delta"] == 0.5

    def test_hemodynamics_frontend_alias_shape(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        cm = _as()
        body = cm.get(f"{_BASE}/analyze/hemodynamics").json()
        assert {"hbo", "hbr", "hbt", "coe"} <= set(body)
        # Non-positive optode separation is refused at validation (422) rather than crashing 500.
        assert (
            cm.post(
                f"{_BASE}/analyze/hemodynamics",
                json={
                    "raw_intensities": [900.0, 900.0],
                    "baseline_intensities": [1000.0, 1000.0],
                    "separation_mm": 0,
                },
            ).status_code
            == 422
        )
        # Single-wavelength list returns a structured insufficient_channels error instead of 500.
        grant_biometrics("fn-user")
        short_wl = cm.post(
            f"{_BASE}/analyze/hemodynamics",
            json={
                "raw_intensities": [900.0, 900.0],
                "baseline_intensities": [1000.0, 1000.0],
                "wavelengths": [760],
            },
        )
        assert short_wl.status_code == 200
        assert short_wl.json()["error"] == "insufficient_channels"


class TestFusionValidate:
    def test_two_modalities_is_medium(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("fn-user")
        cm = _as()
        body = cm.post(
            f"{_BASE}/fusion/validate",
            json={"fnirs": {"hbo": 0.5}, "eeg": {"alpha": 10}},
        ).json()
        assert body == {
            "valid": True,
            "modalities_present": 2,
            "fnirs": True,
            "eeg": True,
            "hrv": False,
            "fusion_quality": "medium",
        }
        # Free-form numeric keys in fusion/analyze refuse booleans, non-numbers and non-finites.
        for bad_payload in (
            {"fnirs": {"hbo": True}},
            {"fnirs": {"hbo": False}},
            {"fnirs": {"hbo": "not-a-number"}},
            {"fnirs": {"hbo": None}},
            {"fnirs": {"hbo": "NaN"}},
            {"fnirs": {"hbo": "Infinity"}},
            {"fnirs": {"hbo": 0.5}, "eeg": {"alpha_power": True}},
            {"fnirs": {"hbo": 0.5}, "hrv": {"rmssd": "NaN"}},
        ):
            bad_resp = cm.post(f"{_BASE}/fusion/analyze", json=bad_payload)
            assert bad_resp.status_code == 400
        # Valid numeric string and fnirs-only payload (eeg=None, hrv=None) succeed cleanly.
        ok_resp = cm.post(f"{_BASE}/fusion/analyze", json={"fnirs": {"hbo": "0.5"}})
        assert ok_resp.status_code == 200
        ok_full = cm.post(
            f"{_BASE}/fusion/analyze",
            json={"fnirs": {"hbo": 0.5}, "eeg": {"alpha_power": 10.0}, "hrv": {"rmssd": 55.0}},
        )
        assert ok_full.status_code == 200

    def test_single_modality_without_fnirs_is_invalid(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("fn-user")
        body = (
            _as()
            .post(
                f"{_BASE}/fusion/validate",
                json={"fnirs": {}, "eeg": {"alpha": 10}},
            )
            .json()
        )
        assert body["valid"] is False
        assert body["modalities_present"] == 1
        assert body["fusion_quality"] == "single"


class TestCatalogues:
    def test_wavelengths(self) -> None:
        body = _as().get(f"{_BASE}/wavelengths").json()
        assert body["wavelengths_nm"] == [760, 850]
        assert body["supported_wavelengths_nm"] == [660, 695, 730, 760, 830, 850, 940]
        assert body["absorption_targets"] == ["HbO2", "HbR"]

    def test_status(self) -> None:
        body = _as().get(f"{_BASE}/status").json()
        assert body["phase"] == 32
        assert body["available"] is True
        assert body["supported_devices"]

    def test_devices_supported_plural_alias(self) -> None:
        body = _as().get(f"{_BASE}/devices/supported").json()
        assert body["devices"]
        assert all({"id", "name", "config"} == set(d) for d in body["devices"])

    def test_protocol_by_id_and_missing(self) -> None:
        cm = _as()
        assert cm.get(f"{_BASE}/protocols/focus_training").json()["id"] == "focus_training"
        assert cm.get(f"{_BASE}/protocols/not-a-protocol").status_code == 404


class TestMapping:
    def test_activation_map_frontend_alias_peak(self) -> None:
        body = _as().get(f"{_BASE}/mapping/activation").json()
        # channel_values {ch1: 0.5, ch2: 0.7} -> ch2 is the peak.
        assert body["peak_region"] == "ch2"
        assert set(body["regions"]) == {"ch1", "ch2"}

    def test_heatmap_post_and_alias(self, grant_biometrics: Callable[[str], None]) -> None:
        grant_biometrics("fn-user")
        cm = _as()
        built = cm.post(
            f"{_BASE}/mapping/heatmap",
            json={
                "activation_map": {
                    "regions": {
                        "left_pfc": {"normalized": 0.6},
                        "right_pfc": {"normalized": -0.7},
                    }
                },
                "resolution": 20,
            },
        ).json()
        assert built["resolution"] == 20
        assert len(built["grid"]) == 20
        assert built["min"] == -1.0 and built["max"] == 1.0
        flat = [cell for row in built["grid"] for cell in row]
        assert max(flat) == pytest.approx(0.6)
        assert min(flat) == pytest.approx(-0.7)
        # The frontend GET alias uses a fixed 50-cell grid.
        assert cm.get(f"{_BASE}/mapping/heatmap").json()["resolution"] == 50
        # Malformed or non-numeric region payloads are refused with HTTP 400 instead of 500.
        for bad_map in (
            {"regions": "not-a-dict"},
            {"regions": {"left_pfc": "not-a-dict"}},
            {"regions": {"left_pfc": {"normalized": True}}},
            {"regions": {"left_pfc": {"normalized": "bad"}}},
            {"regions": {"left_pfc": {"normalized": "NaN"}}},
        ):
            bad_hm = cm.post(
                f"{_BASE}/mapping/heatmap",
                json={"activation_map": bad_map, "resolution": 10},
            )
            assert bad_hm.status_code == 400
        # Missing optional 'normalized' key falls back cleanly without failing.
        empty_hm = cm.post(
            f"{_BASE}/mapping/heatmap",
            json={"activation_map": {"regions": {"left_pfc": {}}}, "resolution": 10},
        )
        assert empty_hm.status_code == 200
        # Absent 'regions' key also succeeds cleanly.
        no_regions = cm.post(
            f"{_BASE}/mapping/heatmap",
            json={"activation_map": {}, "resolution": 10},
        )
        assert no_regions.status_code == 200


class TestAuthContract:
    def test_stateless_surface_still_requires_authentication(self) -> None:
        anon = TestClient(_app)
        assert anon.get(f"{_BASE}/wavelengths").status_code == 401
        assert anon.get(f"{_BASE}/status").status_code == 401
        assert (
            anon.post(
                f"{_BASE}/analyze/signal-quality", json={"raw_data": [1.0, 1.0, 1.0, 1.0]}
            ).status_code
            == 401
        )
