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
request fields whose names match :data:`BIOMETRIC_FIELD`, and for fields with a generic reading
name (:data:`READING_NAME`) that hold a number or a list of numbers or of models, and fails when
a match is in none of the three, when a gated endpoint does not reference a gate, or when an
entry names no route. Fields typed as free-form dictionaries are invisible to the scan, so
operations that receive readings that way are listed by hand.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from types import MappingProxyType

Operation = tuple[str, str]
"""An HTTP method and a route path template, as registered."""

BIOMETRIC_FIELD = re.compile(
    r"^(heart_rate.*|hr_bpm|hr_rr_ms|hrv.*|.*rmssd.*|.*sdnn.*|eeg.*|spo2|rr_intervals?|rr_ms|"
    r".*biometric.*|gaze_.*|fixations|band_powers|lf_hf_ratio|lf_power|hf_power|eda|gsr|"
    r"blood_glucose|glucose.*|hemodynamic.*|hbo.*|hbr.*|ppg|respiratory_rate|breath_rate|"
    r"stress_index)$"
)
"""Request field names that mark a body reading, matched on every nested model field."""

READING_NAME = re.compile(
    r"^(signal|samples|raw_data|raw_intensities|voltage|voltages|readings|audio_samples|metrics)$"
)
"""Generic names that carry a reading when the field holds a number or a list of numbers or models.

An EEG segment named ``signal`` or EEG voltages named ``voltages`` match no body-part name, so
the scan also matches these names on numeric and list fields. A free-form dictionary under one
of them is not matched.
"""

SHORT_READING_NAME = re.compile(r"^(hr|hr_.*|.*_hr|bpm|ibi|ibi_.*|pulse.*|heart.*|ecg.*|ekg.*)$")
"""Abbreviations a caller-chosen name uses for a reading, on top of :data:`BIOMETRIC_FIELD`.

A request field named ``hr`` may be an hour, so the field scan leaves it out; a metric or a
channel a caller names ``hr`` or ``HeartRate`` is a heart reading.
"""

_SEPARATORS = re.compile(r"[\s._-]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def is_biometric_name(name: str) -> bool:
    """Return whether a caller-chosen name (a metric, a channel) names a body reading.

    :data:`BIOMETRIC_FIELD` is written for snake-case field names, so the name is first brought
    into that form: Unicode compatibility forms are folded, runs of spaces, dots, hyphens and
    underscores become one underscore, outer separators are dropped and letters are case-folded,
    both with and without splitting camel-case words. ``Heart_Rate``, ``HeartRate``,
    ``heart-rate``, ``SpO2``, ``HRV_RMSSD`` and `` hrv `` all match, as do the abbreviations in
    :data:`SHORT_READING_NAME`.

    Parameters
    ----------
    name : str
        The name as the caller sent it.

    Returns
    -------
    bool
        ``True`` when any normalised form matches a reading name.
    """
    joined = _SEPARATORS.sub("_", unicodedata.normalize("NFKC", name)).strip("_")
    forms = {joined.casefold(), _CAMEL_BOUNDARY.sub("_", joined).casefold()}
    return any(BIOMETRIC_FIELD.match(form) or SHORT_READING_NAME.match(form) for form in forms)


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
        ("POST", "/api/v1/ans/classify"),
        ("POST", "/api/v1/ans/recommend"),
        ("POST", "/api/v1/ans/session/start"),
        ("POST", "/api/v1/ans/session/update"),
        ("POST", "/api/v2/closedloop/start"),
        ("POST", "/api/v2/closedloop/ingest"),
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
        ("POST", "/api/v1/discovery/polyvagal"),
        ("POST", "/api/v1/discovery/readiness"),
        ("POST", "/api/v1/fnirs/fusion/analyze"),
        ("POST", "/api/v1/fnirs/fusion/validate"),
        ("POST", "/api/v1/hrv/adjust"),
        ("POST", "/api/v1/hrv/scan"),
        ("POST", "/api/v1/apollo/recommend"),
        ("POST", "/api/v1/advancedai/recommend"),
        ("POST", "/api/v3/advanced-ai/learn/session"),
        ("POST", "/api/v3/advanced-ai/protocol/generate"),
        ("POST", "/api/v3/advanced-ai/protocol/real-time-adjust"),
        ("POST", "/api/v3/advanced-ai/recommend"),
        ("POST", "/api/v2/coach/recommend"),
        ("POST", "/api/v2/predictor/recommend"),
        ("POST", "/api/v3/therapy/analyze/biometric-fusion"),
        ("POST", "/api/v3/therapy/analyze/text"),
        ("POST", "/api/v1/analytics/sessions/record"),
        ("POST", "/api/v3/analytics/sessions/record"),
        ("POST", "/api/v1/data/outcomes"),
        ("POST", "/api/v1/sessions/{session_id}/recording"),
        ("POST", "/api/v1/lazarus/sessions/update"),
        ("POST", "/api/v1/coach/{session_id}/message"),
        ("POST", "/api/v1/analytics/session/{session_id}/log/biofeedback"),
        # The reading is a bare number under a caller-named source, invisible to the field scan.
        ("POST", "/api/v2/phase14/biofeedback"),
        ("POST", "/api/v2/breath-pacer/session/{session_id}/hrv"),
        ("POST", "/api/v1/clinical/record"),
        ("POST", "/api/v1/biometrics/loop/adapt"),
        ("POST", "/api/v1/calibration/passport/iaf-from-eeg"),
        # A portable profile document is a free-form string; its biometric_baseline section
        # holds body readings, so the import checks the choice before storing it.
        ("POST", "/api/v1/profile/import"),
        ("POST", "/api/v1/profiles/import"),
        ("POST", "/api/v1/protocols/iaf/from-eeg"),
        ("POST", "/api/v1/fnirs/analyze/hemodynamics"),
        ("POST", "/api/v1/fnirs/analyze/signal-quality"),
        ("POST", "/api/v1/cgm/summary"),
        ("POST", "/api/v1/cgm/hourly"),
        ("POST", "/api/v1/cgm/export/csv"),
        ("POST", "/api/v1/spaceweather/alerts/hrv-correlation"),
        ("POST", "/api/v1/voiceai/voice/analyze"),
        ("POST", "/api/v1/orchestrator/tick"),
        ("POST", "/api/v1/cgm/adaptation"),
        ("POST", "/api/v2/cgm-report/generate-from-data"),
        ("POST", "/api/v1/notifications/rules/evaluate"),
        ("POST", "/api/v3/ai-gen/outcomes"),
        ("POST", "/api/v1/notifications/send"),
        ("POST", "/api/v3/notifications/send"),
        ("POST", "/api/v3/notifications/send-template"),
        ("POST", "/api/v3/notifications/rules/{rule_id}/evaluate"),
        ("POST", "/api/v1/arsis/recommendations"),
        ("POST", "/api/v2/arsis/recommendations"),
        ("POST", "/api/v2/breath-pacer/resonance/test/{test_id}/hrv"),
        ("POST", "/api/v1/biometrics/coherence"),
        ("POST", "/api/v1/biometrics/hrv/add"),
        ("POST", "/api/v1/biometrics/eeg/band_powers"),
        ("POST", "/api/v1/biometrics/eeg/peak_frequency"),
        ("POST", "/api/v1/biometrics/eeg/artifact_check"),
        ("POST", "/api/v1/protocols/theta-gamma/pac"),
        ("POST", "/api/v1/evs/sample"),
        ("POST", "/api/v1/evs/samples"),
        ("POST", "/api/v1/evs/baseline/sample"),
        ("POST", "/api/v1/sleep/tmr/plans/{plan_id}/evaluate-gate"),
    }
)
"""Operations whose endpoint checks ``PUR-BIOMETRIC`` before using the readings."""

_TYPED = (
    "Its reading-like inputs are calibration numbers, not signals: the app sends only the alpha "
    "frequency and breathing resonance the user types, and the SMR, gamma and resting heart rate "
    "fields are numbers a caller supplies. Whether such typed values need PUR-BIOMETRIC is the "
    "owner's and DPO's decision on typed self-reports."
)
_RESEARCH = (
    "Research tool whose data may belong to study participants rather than the caller; the "
    "basis is the study consent, which needs the owner's or DPO's decision."
)

_SOUND = "signal is a sound signal the cymatics view analyses, not a body reading."

PENDING: Mapping[Operation, str] = MappingProxyType(
    {
        ("POST", "/api/v1/scpn/compile"): _TYPED,
        ("POST", "/api/v3/clinical-core/validate/eeg"): _RESEARCH,
        ("POST", "/api/v3/clinical-core/validate/hrv"): _RESEARCH,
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
        ("POST", "/api/v1/cymatics/spectrum"): _SOUND,
        ("POST", "/api/v1/cymatics/images"): _SOUND,
        ("POST", "/api/v1/cymatics/cards"): _SOUND,
        ("PUT", "/api/v1/cymatics/workspace"): _SOUND,
        ("POST", "/api/v2/phase14/adaptive/record-session"): (
            "entrainment and coherence are scores of the session's own entrainment, and alpha_peak "
            "is the IAF setting it ran with; an extra parameter (at any depth) or a modality named "
            "like a body reading is refused (422)."
        ),
        ("POST", "/api/v1/measure-qualifications/{measure_qualification_id}/evidence"): (
            "metrics are the criteria of a measure's qualification evidence, not a reading."
        ),
    }
)
"""Operations whose biometric-looking field names carry no reading, with the reason."""
