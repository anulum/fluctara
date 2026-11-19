# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Which API operations receive biometric values, and how each is handled
"""Inventory of the REST operations that receive biometric values.

``PUR-BIOMETRIC`` is an explicit grant, so an operation that receives heart, brain, skin, gaze
or other body readings checks it with :func:`fluctara.api.v1.privacy.require_biometric_choice`
(or the module's ``_require_biometric_choice`` wrapper, or :func:`biometric_choice_given` where
there is no request to refuse). This module lists every such operation in one of three places:

* :data:`GATED` — the operation's endpoint checks the choice;
* :data:`PENDING` — it receives readings but does not check yet, with the reason;
* :data:`NOT_READINGS` — a field name looks biometric but carries no reading, with the reason.

``tests/integration/test_biometric_route_inventory.py`` scans every registered REST route for
request fields whose names match :data:`BIOMETRIC_FIELD` and fails when a match is in none of
the three, when a gated endpoint does not reference a gate, or when an entry names no route.
Fields typed as free-form dictionaries are invisible to the scan, so operations that receive
readings that way are listed by hand.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType

Operation = tuple[str, str]
"""An HTTP method and a route path template, as registered."""

BIOMETRIC_FIELD = re.compile(
    r"^(heart_rate.*|hr_bpm|hr_rr_ms|hrv.*|.*rmssd.*|.*sdnn.*|eeg.*|spo2|rr_intervals?|rr_ms|"
    r".*biometric.*|gaze_.*|fixations|band_powers|lf_hf_ratio|lf_power|hf_power|eda|gsr|"
    r"blood_glucose|hemodynamic.*|hbo.*|hbr.*|ppg|respiratory_rate|breath_rate|stress_index)$"
)
"""Request field names that mark a body reading, matched on every nested model field."""

GATE_NAMES = frozenset(
    {"require_biometric_choice", "_require_biometric_choice", "biometric_choice_given"}
)
"""Names whose use inside an endpoint counts as checking the biometric choice."""

GATED: frozenset[Operation] = frozenset(
    {
        ("POST", "/api/v1/fnirs/session/start"),
        ("POST", "/api/v1/fnirs/training/start"),
        ("POST", "/api/v1/fnirs/training/{training_id}/feedback"),
        ("POST", "/api/v1/intelligence/optimize/adapt"),
        ("POST", "/api/v1/intelligence/optimize/outcome"),
        ("POST", "/api/v1/intelligence/monitor/start"),
        ("POST", "/api/v1/intelligence/monitor/sample"),
        ("POST", "/api/v1/intelligence/effectiveness"),
        ("POST", "/api/v2/monitor/session/start"),
        ("POST", "/api/v2/monitor/session/{session_id}/sample"),
        ("POST", "/api/v2/monitor/baseline"),
        ("POST", "/api/v2/monitor/baseline/calculate"),
        ("POST", "/api/v2/apple-watch/session/start"),
        ("POST", "/api/v2/apple-watch/healthkit/push"),
        ("POST", "/api/v2/terra/webhook"),
        ("GET", "/api/v1/ans/classify"),
        ("POST", "/api/v1/ans/recommend"),
        ("POST", "/api/v1/ans/session/start"),
        ("POST", "/api/v1/ans/session/update"),
        ("POST", "/api/v2/closedloop/start"),
        ("POST", "/api/v2/closedloop/ingest"),
        ("POST", "/api/v2/multiperson/rooms/{room_id}/biometrics"),
        ("POST", "/api/v3/ai/session/start"),
        ("POST", "/api/v3/ai/session/update"),
        ("POST", "/api/v3/ai/session/end"),
        ("POST", "/api/v3/ai/predict/outcome"),
        ("POST", "/api/v3/ai/protocol/optimize"),
        ("POST", "/api/v5/ai-content/generate"),
        ("POST", "/api/v5/ai-content/adapt"),
        ("POST", "/api/v5/ai-content/dynamic-mix"),
        ("POST", "/api/v3/xr/eye-tracking/record"),
        ("POST", "/api/v3/webxr/session/{session_id}/eye"),
        ("POST", "/api/v3/webxr/session/{session_id}/biometrics"),
        ("POST", "/api/v2/adaptive/session/{session_id}/baseline"),
        ("POST", "/api/v2/adaptive/session/{session_id}/sample"),
        ("POST", "/api/v2/effectiveness/baseline"),
        ("POST", "/api/v2/effectiveness/calculate"),
        ("POST", "/api/v2/vibrana-entrainment/sync/audio-biometric"),
        ("POST", "/api/v1/protocols/ans/select"),
    }
)
"""Operations whose endpoint checks ``PUR-BIOMETRIC`` before using the readings."""

_APP = "Called by the app: gating needs the owner's decision and the page's 403 handling."
_RESEARCH = (
    "Research tool whose data may belong to study participants rather than the caller; the "
    "basis is the study consent, which needs the owner's or DPO's decision."
)
_NEXT = "Receives readings without checking the choice; scheduled for gating."

PENDING: Mapping[Operation, str] = MappingProxyType(
    {
        ("POST", "/api/v1/arsis/recommendations"): _APP,
        ("POST", "/api/v2/arsis/recommendations"): _APP,
        ("POST", "/api/v1/biometrics/coherence"): _APP,
        ("POST", "/api/v1/biometrics/hrv/add"): _APP,
        ("POST", "/api/v2/breath-pacer/resonance/test/{test_id}/hrv"): _APP,
        ("POST", "/api/v3/clinical-core/validate/eeg"): _RESEARCH,
        ("POST", "/api/v3/clinical-core/validate/hrv"): _RESEARCH,
        ("POST", "/api/v1/clinical/record"): _NEXT,
        ("POST", "/api/v1/data/outcomes"): _NEXT,
        ("POST", "/api/v1/advancedai/recommend"): _NEXT,
        ("POST", "/api/v3/advanced-ai/learn/session"): _NEXT,
        ("POST", "/api/v3/advanced-ai/protocol/generate"): _NEXT,
        ("POST", "/api/v3/advanced-ai/protocol/real-time-adjust"): _NEXT,
        ("POST", "/api/v3/advanced-ai/recommend"): _NEXT,
        ("POST", "/api/v1/analytics/sessions/record"): _NEXT,
        ("POST", "/api/v3/analytics/sessions/record"): _NEXT,
        ("GET", "/api/v1/apollo/recommend"): _NEXT,
        ("POST", "/api/v1/coach/{session_id}/message"): _NEXT,
        ("POST", "/api/v2/breath-pacer/session/{session_id}/hrv"): _NEXT,
        ("POST", "/api/v1/analytics/session/{session_id}/log/biofeedback"): _NEXT,
        ("POST", "/api/v2/coach/recommend"): _NEXT,
        ("POST", "/api/v1/discovery/polyvagal"): _NEXT,
        ("POST", "/api/v1/discovery/readiness"): _NEXT,
        ("POST", "/api/v1/fnirs/fusion/analyze"): _NEXT,
        ("POST", "/api/v1/fnirs/fusion/validate"): _NEXT,
        ("POST", "/api/v1/hrv/adjust"): _NEXT,
        ("POST", "/api/v1/hrv/scan"): _NEXT,
        ("POST", "/api/v1/lazarus/sessions/update"): _NEXT,
        ("POST", "/api/v2/predictor/recommend"): _NEXT,
        ("POST", "/api/v1/sessions/{session_id}/recording"): _NEXT,
        ("POST", "/api/v3/therapy/analyze/biometric-fusion"): _NEXT,
        ("POST", "/api/v3/therapy/analyze/text"): _NEXT,
    }
)
"""Operations that receive readings without checking the choice yet, with the reason."""

NOT_READINGS: Mapping[Operation, str] = MappingProxyType(
    {
        ("POST", "/api/v1/devices/connect"): (
            "eeg_frequency_hz and hr_bpm set a synthetic device's generator, "
            "not a person's reading."
        ),
        ("POST", "/api/v2/vibrana-entrainment/configure"): (
            "biometric_override is a sync setting, not a reading."
        ),
    }
)
"""Operations whose biometric-looking field names carry no reading, with the reason."""
