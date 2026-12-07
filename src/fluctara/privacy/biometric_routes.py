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
request fields that carry a reading:

* a name matching :data:`BIOMETRIC_FIELD`;
* a number, or a list of numbers or of models, whose name is a generic reading name
  (:data:`READING_NAME`), or declares a body quantity (:data:`PHYSIOLOGICAL_QUANTITIES`) or a unit
  only body readings carry (:data:`PHYSIOLOGICAL_UNITS`, or :data:`PHYSIOLOGICAL_UNIT_SYMBOL` in
  its description); or
* a series of numbers that declares neither, which counts as a reading until its operation is
  classified, so a new signal field fails closed.

The scan fails when a match is in none of the three lists, when a gated endpoint does not
reference a gate, or when an entry names no route. Fields typed as free-form dictionaries or
strings are invisible to the scan, so gated operations that receive readings that way are listed
in :data:`SEEN_BY_HAND` with the reason. Every gated operation is seen by the scan or by hand, so
taking any operation off :data:`GATED` fails the inventory.

The quantity and unit vocabulary is the route scan's only. :func:`is_biometric_name`, which
classifies caller-chosen metric and channel names at run time, still uses :data:`BIOMETRIC_FIELD`
and :data:`SHORT_READING_NAME`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from types import MappingProxyType

Operation = tuple[str, str]
"""An HTTP method and a route path template, as registered."""

BIOMETRIC_FIELD = re.compile(
    r"^(heart_rate.*|hr_bpm|hr_rr_ms|hrv.*|.*rmssd.*|.*sdnn.*|eeg.*|.*eog.*|ecg_.*|scg_.*|"
    r"spo2|etco2.*|co2_.*|rr_intervals?|rr_ms|.*biometric.*|gaze_.*|pupil.*|fixations|"
    r"band_powers|lf_hf_ratio|lf_power|hf_power|eda|gsr|blood_glucose|glucose.*|"
    r"hemodynamic.*|hbo.*|hbr.*|ppg|ppg_.*|respiratory_rate|breath_rate|thoracic.*|"
    r"abdominal.*|stress_index)$"
)
"""Request field names that mark a body reading, matched on every nested model field."""

READING_NAME = re.compile(
    r"^(signal|samples|raw_data|raw_intensities|intensities|data_time_series|"
    r"voltage|voltages|readings|audio_samples|metrics)$"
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

PHYSIOLOGICAL_QUANTITIES = frozenset(
    {
        # Electrical body signals and the sensors that record them.
        "ecg",
        "ekg",
        "eeg",
        "emg",
        "eog",
        "veog",
        "heog",
        # Mechanical and optical cardiac signals and their intervals.
        "ppg",
        "bvp",
        "scg",
        "bcg",
        "pep",
        "lvet",
        "ptt",
        "pat",
        "ibi",
        "rr",
        "hrv",
        "rmssd",
        "sdnn",
        "heart",
        # Respiration, inductance bands and expired gas.
        "respiratory",
        "respiration",
        "rip",
        "thoracic",
        "abdominal",
        "ribcage",
        "abdomen",
        "co2",
        "etco2",
        "capnogram",
        "spo2",
        # Eyes.
        "pupil",
        "gaze",
        "saccade",
        "saccades",
        "blink",
        "blinks",
        # Blood, skin, haemodynamics and movement.
        "glucose",
        "eda",
        "gsr",
        "hbo",
        "hbo2",
        "hbr",
        "hbt",
        "nirs",
        "fnirs",
        "actigraphy",
    }
)
"""Name tokens that declare a body quantity, matched on numeric fields by the route scan.

A request field name is split on underscores and case-folded; a numeric field with any of these
tokens carries a reading (``veog_uv``, ``thoracic``, ``ecg_r_peak_times_s``). ``hr`` is left out,
as in the field scan before, because it may be an hour, and ``pulse`` because an isochronic
pulse rate is a sound setting.
"""

PHYSIOLOGICAL_UNITS = frozenset({"uv", "mv", "mmhg", "umol", "mmol", "mgdl"})
"""Unit tokens only body readings carry here: microvolts, millivolts, millimetres of mercury,
micromoles, millimoles and milligrams per decilitre. Beats per minute is left out because a
tempo uses it too.
"""

PHYSIOLOGICAL_UNIT_SYMBOL = re.compile(r"µV|μV|\buV\b|\bmV\b|mmHg|µmol|μmol|mmol/L|mg/dL")
"""Unit symbols that, in a field's description, declare the field a body reading."""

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
        ("POST", "/api/v1/research/bids-export"),
        ("POST", "/api/v1/optical/mbll"),
        ("POST", "/api/v1/optical/bids-nirs-export"),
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
        ("POST", "/api/v1/ans/cardiorespiratory/rip"),
        ("POST", "/api/v1/ans/cardiorespiratory/capnography-guard"),
        ("POST", "/api/v1/ans/cardiorespiratory/scg-ptt"),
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
        ("POST", "/api/v1/closedloop/ocular/pupillometry"),
        ("POST", "/api/v1/closedloop/ocular/eog"),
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
        ("POST", "/api/v2/phase14/biofeedback"),
        ("POST", "/api/v2/breath-pacer/session/{session_id}/hrv"),
        ("POST", "/api/v1/clinical/record"),
        ("POST", "/api/v1/biometrics/loop/adapt"),
        ("POST", "/api/v1/calibration/passport/iaf-from-eeg"),
        ("POST", "/api/v1/profile/import"),
        ("POST", "/api/v1/profiles/import"),
        ("POST", "/api/v1/protocols/iaf/from-eeg"),
        ("POST", "/api/v1/protocol-packages/myography/semg"),
        ("POST", "/api/v1/protocol-packages/myography/baropodometry"),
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

_FREE_FORM = (
    "Its readings arrive in a free-form dictionary under caller-chosen names, which the field "
    "scan cannot see."
)
_STARTS = (
    "The request carries no reading; the endpoint checks the choice because it starts a "
    "session that processes the caller's readings."
)

SEEN_BY_HAND: Mapping[Operation, str] = MappingProxyType(
    {
        ("POST", "/api/v1/fnirs/training/{training_id}/feedback"): _FREE_FORM,
        ("POST", "/api/v1/intelligence/effectiveness"): _FREE_FORM,
        ("POST", "/api/v1/notifications/rules/evaluate"): _FREE_FORM,
        ("POST", "/api/v1/notifications/send"): _FREE_FORM,
        ("POST", "/api/v1/orchestrator/tick"): _FREE_FORM,
        ("POST", "/api/v2/apple-watch/healthkit/push"): _FREE_FORM,
        ("POST", "/api/v2/cgm-report/generate-from-data"): _FREE_FORM,
        ("POST", "/api/v2/effectiveness/calculate"): _FREE_FORM,
        ("POST", "/api/v3/ai-gen/outcomes"): _FREE_FORM,
        ("POST", "/api/v3/notifications/rules/{rule_id}/evaluate"): _FREE_FORM,
        ("POST", "/api/v3/notifications/send"): _FREE_FORM,
        ("POST", "/api/v3/notifications/send-template"): _FREE_FORM,
        ("POST", "/api/v1/profile/import"): (
            "A portable profile document is a free-form string; its biometric_baseline section "
            "holds body readings, so the import checks the choice before storing it."
        ),
        ("POST", "/api/v1/profiles/import"): (
            "A portable profile document is a free-form string; its biometric_baseline section "
            "holds body readings, so the import checks the choice before storing it."
        ),
        ("POST", "/api/v2/terra/webhook"): (
            "The wearable readings arrive inside the signed webhook payload, a string."
        ),
        ("POST", "/api/v2/phase14/biofeedback"): (
            "The reading is a bare number under a caller-named source."
        ),
        ("POST", "/api/v1/fnirs/session/start"): _STARTS,
        ("POST", "/api/v1/fnirs/training/start"): _STARTS,
        ("POST", "/api/v1/intelligence/monitor/start"): _STARTS,
        ("POST", "/api/v2/apple-watch/session/start"): _STARTS,
        ("POST", "/api/v2/closedloop/start"): _STARTS,
        ("POST", "/api/v2/monitor/session/start"): _STARTS,
    }
)
"""Gated operations whose readings the field scan cannot see, with the reason.

An entry must also be in :data:`GATED`, and must not be one the scan sees, so the two lists
together pin every gated operation.
"""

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

_CALCULATOR = (
    "A stateless statistic over caller-supplied numbers, which may be readings; nothing is "
    "stored or linked to a person. Whether such calculators need PUR-BIOMETRIC is the owner's "
    "and DPO's decision."
)
_QUESTIONNAIRE = (
    "responses are a questionnaire's item answers, a self-report rather than a body reading."
)

PENDING: Mapping[Operation, str] = MappingProxyType(
    {
        ("POST", "/api/v1/scpn/compile"): _TYPED,
        ("POST", "/api/v3/clinical-core/validate/eeg"): _RESEARCH,
        ("POST", "/api/v3/clinical-core/validate/hrv"): _RESEARCH,
        ("POST", "/api/v3/research-core/analysis/anova"): _RESEARCH,
        ("POST", "/api/v3/research-core/analysis/ttest"): _RESEARCH,
        ("POST", "/api/v1/clinicalvalidation/statistics/effect-size"): _CALCULATOR,
        ("POST", "/api/v1/clinicalvalidation/statistics/responder-rate"): _CALCULATOR,
        ("POST", "/api/v1/clinicalvalidation/statistics/t-test"): _CALCULATOR,
        ("POST", "/api/v1/discovery/reproducibility"): _CALCULATOR,
        ("POST", "/api/v1/federated/stats/private"): _CALCULATOR,
        ("POST", "/api/v3/scip/sessions/{session_id}/record"): (
            "A patient's session record whose pre-, post- and peak r_global values may be "
            "measured synchrony rather than settings; whether they are readings is the owner's "
            "and DPO's decision."
        ),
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
        ("POST", "/api/v1/clinicalvalidation/assessments/record"): _QUESTIONNAIRE,
        ("POST", "/api/v1/clinicalvalidation/instruments/score"): _QUESTIONNAIRE,
        ("POST", "/api/v1/federated/rounds/{rid}/submit"): (
            "weights are the parameters of a federated model update an operator submits."
        ),
        ("POST", "/api/v1/somatic/mapping"): (
            "frequencies are sound frequencies routed onto the somatic node layout."
        ),
        ("POST", "/api/v1/vibrana/petals/activate"): (
            "petals are indices of the 13-fold pattern to activate."
        ),
        ("POST", "/api/v2/breath-pacer/resonance/test/start"): (
            "frequencies_to_test are the breathing pace frequencies the test will guide."
        ),
        ("POST", "/api/v3/scpn/init"): "initial_phases seed the solver's oscillators.",
        ("POST", "/generate-preset"): "carrier_frequencies are audio carrier frequencies.",
    }
)
"""Operations whose biometric-looking names or unlabelled number series carry no reading."""
