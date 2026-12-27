# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensor Router Lazy Device Import Tests
"""Subprocess import-budget and constant-parity tests for sensor API routers.

Verifies that importing ``fluctara.api.v1.ans``, ``fluctara.api.v1.closedloop``,
``fluctara.api.v1.optical``, and their sub-routers defers heavy device and SciPy
imports until a route handler is actually invoked.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import pytest

_ANS_MODULE_BUDGET = 950


def _probe_cold_import(script: str) -> dict[str, Any]:
    """Execute ``script`` in a fresh Python interpreter and return parsed JSON."""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip())
    assert isinstance(payload, dict)
    return payload


def test_ans_router_import_defers_device_and_scipy_stacks() -> None:
    """Importing ``fluctara.api.v1.ans`` stays within budget and defers device stacks."""
    script = (
        "import json, sys; "
        "import fluctara.api.v1.ans as ans_mod; "
        "import fluctara.api.v1.ans_cardiorespiratory as sub_mod; "
        "watched = ('fluctara.devices', 'fluctara.devices.cardiorespiratory', "
        "'scipy', 'brainflow', 'pylsl'); "
        "before = {k: any(m == k or m.startswith(k + '.') for m in sys.modules) for k in watched}; "
        "count_before = len(sys.modules); "
        "profiles = sub_mod.cardiorespiratory_profiles(); "
        "after = 'fluctara.devices.cardiorespiratory.capnography' in sys.modules; "
        "print(json.dumps({'before': before, 'count_before': count_before, "
        "'after': after, 'rip_count': len(profiles['rip_profiles']), "
        "'router_prefix': ans_mod.router.prefix}))"
    )
    data = _probe_cold_import(script)
    assert data["before"] == {
        "fluctara.devices": False,
        "fluctara.devices.cardiorespiratory": False,
        "scipy": False,
        "brainflow": False,
        "pylsl": False,
    }
    assert data["count_before"] <= _ANS_MODULE_BUDGET
    assert data["after"] is True
    assert data["rip_count"] > 0
    assert data["router_prefix"] == "/api/v1/ans"


def test_closedloop_router_import_defers_ocular_and_scipy_stacks() -> None:
    """Importing ``fluctara.api.v1.closedloop`` defers SciPy and ocular device modules."""
    script = (
        "import json, sys; "
        "import fluctara.api.v1.closedloop as cl_mod; "
        "import fluctara.api.v1.closedloop_ocular as sub_mod; "
        "watched = ('fluctara.devices.ocular', 'scipy'); "
        "before = {k: any(m == k or m.startswith(k + '.') for m in sys.modules) for k in watched}; "
        "profiles = sub_mod.ocular_profiles(); "
        "after = 'fluctara.devices.ocular.pupil_lsl' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after, "
        "'profile_count': len(profiles['profiles']), 'router_prefix': cl_mod.router.prefix}))"
    )
    data = _probe_cold_import(script)
    assert data["before"] == {
        "fluctara.devices.ocular": False,
        "scipy": False,
    }
    assert data["after"] is True
    assert data["profile_count"] > 0
    assert data["router_prefix"] == "/api/v1/closedloop"


@pytest.mark.parametrize(
    ("module_name", "handler_call", "expected_loaded"),
    [
        (
            "fluctara.api.v1.ans_cardiorespiratory",
            "mod.cardiorespiratory_profiles()",
            "fluctara.devices.cardiorespiratory.dual_rip",
        ),
        (
            "fluctara.api.v1.closedloop_ocular",
            "mod.ocular_profiles()",
            "fluctara.devices.ocular.pupil_lsl",
        ),
        (
            "fluctara.api.v1.optical",
            "mod.get_optical_profiles()",
            "fluctara.devices.optical.fnirs_lsl",
        ),
    ],
)
def test_sensor_subrouter_direct_import_defers_all_device_stacks(
    module_name: str,
    handler_call: str,
    expected_loaded: str,
) -> None:
    """Importing each sensor router directly defers ``fluctara.devices`` and heavy stacks."""
    script = (
        "import importlib, json, sys; "
        f"mod = importlib.import_module({module_name!r}); "
        "watched = ('fluctara.devices', 'scipy', 'brainflow', 'pylsl', "
        "'fluctara.research.bids_nirs'); "
        "before = {k: any(m == k or m.startswith(k + '.') for m in sys.modules) for k in watched}; "
        f"{handler_call}; "
        f"after = {expected_loaded!r} in sys.modules; "
        "print(json.dumps({'before': before, 'after': after}))"
    )
    data = _probe_cold_import(script)
    assert data["before"] == {
        "fluctara.devices": False,
        "scipy": False,
        "brainflow": False,
        "pylsl": False,
        "fluctara.research.bids_nirs": False,
    }
    assert data["after"] is True


def test_sensor_router_schema_defaults_match_device_constants() -> None:
    """Pure-Python request schema defaults stay equal to canonical device module constants."""
    from fluctara.api.v1.ans_cardiorespiratory import CapnographyGuardRequest
    from fluctara.api.v1.closedloop_ocular import EogRequest, PupillometryRequest
    from fluctara.devices.cardiorespiratory.capnography import (
        DEFAULT_HYPOCAPNIA_MAX_BPM,
        HYPOCAPNIA_ETCO2_THRESHOLD_MMHG,
        MIN_SAFE_PACING_BPM,
    )
    from fluctara.devices.ocular.eog_extractor import (
        DEFAULT_BLINK_MASK_HALF_WINDOW_S,
        DEFAULT_BLINK_THRESHOLD_UV,
        DEFAULT_SACCADE_VELOCITY_UV_S,
    )
    from fluctara.devices.ocular.pupil_lsl import (
        DEFAULT_MAX_BLINK_INTERP_MS,
        DEFAULT_MIN_CONFIDENCE,
        MAX_PHYSIOLOGICAL_PUPIL_MM,
        MIN_PHYSIOLOGICAL_PUPIL_MM,
    )

    cap_fields = CapnographyGuardRequest.model_fields
    assert cap_fields["threshold_mmhg"].default == HYPOCAPNIA_ETCO2_THRESHOLD_MMHG
    assert cap_fields["slowdown_cap_bpm"].default == DEFAULT_HYPOCAPNIA_MAX_BPM
    cap_ge = next(m.ge for m in cap_fields["slowdown_cap_bpm"].metadata if hasattr(m, "ge"))
    assert cap_ge == MIN_SAFE_PACING_BPM

    pupil_fields = PupillometryRequest.model_fields
    assert pupil_fields["min_confidence"].default == DEFAULT_MIN_CONFIDENCE
    assert pupil_fields["max_blink_interp_ms"].default == DEFAULT_MAX_BLINK_INTERP_MS
    pupil_ge = next(m.ge for m in pupil_fields["baseline_pupil_mm"].metadata if hasattr(m, "ge"))
    pupil_le = next(m.le for m in pupil_fields["baseline_pupil_mm"].metadata if hasattr(m, "le"))
    assert pupil_ge == MIN_PHYSIOLOGICAL_PUPIL_MM
    assert pupil_le == MAX_PHYSIOLOGICAL_PUPIL_MM

    eog_fields = EogRequest.model_fields
    assert eog_fields["blink_threshold_uv"].default == DEFAULT_BLINK_THRESHOLD_UV
    assert eog_fields["saccade_velocity_uv_s"].default == DEFAULT_SACCADE_VELOCITY_UV_S
    assert eog_fields["blink_mask_half_window_s"].default == DEFAULT_BLINK_MASK_HALF_WINDOW_S
