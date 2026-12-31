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

A fourth list, :data:`FREE_FORM_NOT_READINGS`, explains the writing operations whose body holds a
free-form mapping that carries no reading.

``tests/integration/test_biometric_route_inventory.py`` scans every registered REST route for
request fields that carry a reading:

* a name matching :data:`BIOMETRIC_FIELD`, an EVS or IAF token, individual alpha
  frequency, alpha peak or a measured washout effect;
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

Readings can also arrive under names the caller chooses: inside a free-form mapping (a ``dict``
or ``Any`` body, or such a field at any depth of a body model or typed dictionary), or in a body
model that keeps
unknown keys (``extra="allow"``). The scan finds every writing
operation that has one, and fails unless the operation is gated, pending, in
:data:`NOT_READINGS`, or in :data:`FREE_FORM_NOT_READINGS`, so a new route with a free-form body
must be classified before it lands.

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
    {
        "require_biometric_choice",
        "_require_biometric_choice",
        "biometric_choice_given",
        "reserve_biometric_write",
        "score_write",
    }
)
"""Names whose use inside an endpoint counts as checking the biometric choice."""

_SLEEP_REPORTS: frozenset[Operation] = frozenset(
    {
        ("GET", "/api/v1/sleep/sessions"),
        ("GET", "/api/v1/sleep/sessions/{session_id}"),
        ("POST", "/api/v1/sleep/sessions/start"),
        ("POST", "/api/v1/sleep/sessions/{session_id}/stage"),
        ("POST", "/api/v1/sleep/sessions/{session_id}/stop"),
        ("GET", "/api/v1/sleep/dreams"),
        ("POST", "/api/v1/sleep/dreams/start"),
        ("POST", "/api/v1/sleep/dreams/{session_id}/cue"),
        ("POST", "/api/v1/sleep/dreams/{session_id}/stop"),
        ("POST", "/api/v1/sleep/tmr/plans/{plan_id}/recall"),
        ("GET", "/api/v1/sleep/tmr/plans"),
    }
)

_QUESTIONNAIRE_RESPONSES: frozenset[Operation] = frozenset(
    {
        ("POST", "/api/v1/personalization/questionnaires/submit"),
        ("POST", "/api/v1/personalization/questionnaires/responses"),
        ("GET", "/api/v1/personalization/questionnaires/responses"),
        ("GET", "/api/v1/personalization/questionnaires/responses/{session_id}"),
        ("GET", "/api/v1/personalization/questionnaires/recommended-battery"),
    }
)

_WELLNESS_REPORTS: frozenset[Operation] = frozenset(
    {
        ("GET", "/api/v1/wellnessai/dashboard"),
        ("GET", "/api/v1/wellnessai/dashboard/{path_user_id}"),
        ("POST", "/api/v1/wellnessai/data/batch"),
        ("GET", "/api/v1/wellnessai/data/history"),
        ("POST", "/api/v1/wellnessai/data/record"),
        ("GET", "/api/v1/wellnessai/data/{path_user_id}/history"),
        ("POST", "/api/v1/wellnessai/insights/daily"),
        ("GET", "/api/v1/wellnessai/insights/summary"),
        ("GET", "/api/v1/wellnessai/insights/{path_user_id}/summary"),
        ("GET", "/api/v1/wellnessai/patterns/{metric}"),
        ("GET", "/api/v1/wellnessai/patterns/{path_user_id}/{metric}"),
        ("POST", "/api/v1/wellnessai/predict"),
        ("POST", "/api/v1/wellnessai/predict/trajectory"),
        ("POST", "/api/v1/wellnessai/recommendations"),
        ("POST", "/api/v1/wellnessai/risk/assess"),
        ("POST", "/api/v1/wellnessai/risk/monitor"),
        ("POST", "/api/v1/wellnessai/trends"),
        ("GET", "/api/v3/wellness-ai/dashboard/{user_id}"),
        ("GET", "/api/v3/wellness-ai/dashboard/{user_id}/quick-actions"),
        ("POST", "/api/v3/wellness-ai/data/batch"),
        ("POST", "/api/v3/wellness-ai/data/record"),
        ("GET", "/api/v3/wellness-ai/data/{user_id}/history"),
        ("POST", "/api/v3/wellness-ai/insights/daily"),
        ("GET", "/api/v3/wellness-ai/insights/{user_id}/summary"),
        ("GET", "/api/v3/wellness-ai/patterns/{user_id}/{metric}"),
        ("POST", "/api/v3/wellness-ai/predict"),
        ("POST", "/api/v3/wellness-ai/predict/trajectory"),
        ("POST", "/api/v3/wellness-ai/recommendations"),
        ("POST", "/api/v3/wellness-ai/risk/assess"),
        ("POST", "/api/v3/wellness-ai/risk/monitor"),
        ("POST", "/api/v3/wellness-ai/trends"),
    }
)
"""Operations that take reported values or consult stored wellness history."""

GATED: frozenset[Operation] = frozenset(
    {
        ("PATCH", "/api/v1/personalization/profile"),
        ("PATCH", "/api/v1/privacy/rectification/profile"),
        ("POST", "/api/v1/calibration/passport"),
        ("POST", "/api/v1/coach/{session_id}/debrief"),
        ("POST", "/api/v1/discovery/dose"),
        ("POST", "/api/v1/discovery/reproducibility"),
        ("POST", "/api/v1/discovery/washout/baseline"),
        ("POST", "/api/v1/discovery/washout/peak"),
        ("POST", "/api/v1/discovery/washout/{user_id}/baseline"),
        ("POST", "/api/v1/discovery/washout/{user_id}/peak"),
        ("POST", "/api/v1/federated/aggregate"),
        ("POST", "/api/v1/personalization/personalize"),
        ("POST", "/api/v1/personalization/preferences"),
        ("POST", "/api/v1/protocolgen/outcomes"),
        ("POST", "/api/v1/theta-gamma/personalize"),
        ("POST", "/api/v1/theta-gamma/session/start"),
        ("POST", "/api/v2/phase14/adaptive/import"),
        ("POST", "/api/v2/phase14/adaptive/record-session"),
        ("POST", "/api/v3/coach/record"),
        ("POST", "/api/v3/advanced-sleep/debt/calculate"),
        ("POST", "/api/v1/advancedai/protocol/generate"),
        ("POST", "/api/v1/health-data/observations"),
        ("GET", "/api/v1/health-data/observations"),
        ("GET", "/api/v1/self-tracking-studies"),
        ("GET", "/api/v1/self-tracking-studies/{study_id}"),
        ("POST", "/api/v1/self-tracking-studies/{study_id}/periods/{period_index}/observation"),
        ("POST", "/api/v1/self-tracking-studies/{study_id}/events"),
        ("GET", "/api/v1/self-tracking-studies/{study_id}/analysis"),
        ("GET", "/api/v1/self-tracking-studies/{study_id}/export"),
        ("GET", "/api/v1/health-data/observations/{observation_id}"),
        ("DELETE", "/api/v1/health-data/observations/{observation_id}"),
        ("GET", "/api/v1/health-data/today"),
        ("GET", "/api/v1/health-data/trends/{type_id}"),
        ("DELETE", "/api/v1/health-data/consents/{consent_id}"),
        ("GET", "/api/v1/schedule/week"),
        ("POST", "/api/v1/therapy/mood/entry"),
        ("GET", "/api/v1/therapy/mood/entries"),
        ("GET", "/api/v1/therapy/mood/summary"),
        ("POST", "/api/v1/therapy/assessments/{measure_id}/score"),
        ("GET", "/api/v1/therapy/assessments/{measure_id}/progress"),
        ("POST", "/api/v3/therapy/mood/entry"),
        ("GET", "/api/v3/therapy/mood/entries/{path_user_id}"),
        ("GET", "/api/v3/therapy/mood/summary/{path_user_id}"),
        ("POST", "/api/v3/therapy/assessments/{measure_id}/score"),
        ("GET", "/api/v3/therapy/assessments/{measure_id}/progress/{path_user_id}"),
        ("GET", "/api/v1/therapy/profile"),
        ("PATCH", "/api/v1/therapy/profile"),
        ("POST", "/api/v1/therapy/interventions/recommend"),
        ("POST", "/api/v3/therapy/interventions/recommend"),
        ("POST", "/api/v5/ai-content/session/{session_id}/complete"),
        *_SLEEP_REPORTS,
        *_QUESTIONNAIRE_RESPONSES,
        *_WELLNESS_REPORTS,
        ("POST", "/api/v1/voiceai/twin"),
        ("POST", "/api/v1/voiceai/twin/{path_user_id}"),
        ("GET", "/api/v1/voiceai/twin"),
        ("GET", "/api/v1/voiceai/twin/{path_user_id}"),
        ("POST", "/api/v3/ai-voice/digital-twin/create"),
        ("POST", "/api/v3/ai-voice/digital-twin/{twin_id}/recommend"),
        ("POST", "/api/v1/scpn/compile"),
        ("POST", "/api/v1/fnirs/session/start"),
        ("POST", "/api/v1/fnirs/training/start"),
        ("POST", "/api/v1/fnirs/training/{training_id}/feedback"),
        ("POST", "/api/v1/research/bids-export"),
        ("POST", "/api/v1/optical/mbll"),
        ("POST", "/api/v1/optical/bids-nirs-export"),
        ("GET", "/api/v1/intelligence/recommend"),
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
        ("POST", "/api/v1/closedloop/safety-flight"),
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
        ("PATCH", "/api/v1/sessions/{session_id}"),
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
        ("POST", "/api/v1/fnirs/analyze/laterality"),
        ("POST", "/api/v1/fnirs/analyze/activation"),
        ("POST", "/api/v1/cgm/summary"),
        ("POST", "/api/v1/cgm/hourly"),
        ("POST", "/api/v1/cgm/export/csv"),
        ("POST", "/api/v1/spaceweather/alerts/hrv-correlation"),
        ("POST", "/api/v1/voiceai/voice/analyze"),
        ("POST", "/api/v1/orchestrator/tick"),
        ("POST", "/api/v1/cgm/adaptation"),
        ("POST", "/api/v1/measure-qualifications/thermal-biochem/egg"),
        ("POST", "/api/v1/measure-qualifications/thermal-biochem/sweat"),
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
        # Owner decision 2026-12-16: stateless statistics over numbers that may be readings
        # check the choice (fail-safe), and a SCIP session record that carries its measured
        # synchrony needs it.
        ("POST", "/api/v3/research-core/analysis/anova"),
        ("POST", "/api/v3/research-core/analysis/ttest"),
        ("POST", "/api/v1/clinicalvalidation/statistics/effect-size"),
        ("POST", "/api/v1/clinicalvalidation/statistics/responder-rate"),
        ("POST", "/api/v1/clinicalvalidation/statistics/t-test"),
        ("POST", "/api/v1/federated/stats/private"),
        ("POST", "/api/v3/scip/sessions/{session_id}/record"),
        # Owner decision 2026-12-16 (follow-up): the same rule for fNIRS mapping and the v3
        # clinical statistics.
        ("POST", "/api/v1/fnirs/mapping/activation"),
        ("POST", "/api/v1/fnirs/mapping/heatmap"),
        ("POST", "/api/v3/clinical/statistics/effect-size"),
        ("POST", "/api/v3/clinical/statistics/t-test"),
        ("POST", "/api/v3/clinical/statistics/responder-rate"),
    }
)
"""Operations whose endpoint checks ``PUR-BIOMETRIC`` before using the readings."""

_FREE_FORM = (
    "Its readings arrive in a free-form dictionary under caller-chosen names, which the field "
    "scan cannot see."
)
_SCORE_STATISTIC = (
    "A stateless statistic over score-named number lists, which may be readings; gated "
    "fail-safe like its /api/v1/clinicalvalidation twin (owner decision 2026-12-16)."
)
_STARTS = (
    "The request carries no reading; the endpoint checks the choice because it starts a "
    "session that processes the caller's readings."
)

SEEN_BY_HAND: Mapping[Operation, str] = MappingProxyType(
    {
        ("GET", "/api/v1/intelligence/recommend"): (
            "An optional duration requests a projection from the caller's stored session scores."
        ),
        ("POST", "/api/v1/personalization/preferences"): (
            "Preferences can contain nested readings alongside unrelated settings."
        ),
        ("POST", "/api/v3/advanced-sleep/debt/calculate"): (
            "A non-empty history supplies personal sleep hours and quality in free-form entries."
        ),
        ("POST", "/api/v1/advancedai/protocol/generate"): (
            "Current state may include reported stress or fatigue."
        ),
        (
            "POST",
            "/api/v1/health-data/observations",
        ): "Values, intervals and notes can contain personal health reports.",
        ("GET", "/api/v1/self-tracking-studies"): (
            "Leave study observations and reported event text out without the choice."
        ),
        ("GET", "/api/v1/self-tracking-studies/{study_id}"): (
            "Leave the study's observations and reported event text out without the choice."
        ),
        ("POST", "/api/v1/self-tracking-studies/{study_id}/periods/{period_index}/observation"): (
            "An outcome value and note are a typed personal health report."
        ),
        ("POST", "/api/v1/self-tracking-studies/{study_id}/events"): (
            "Deviation and adverse-event text is a personal health report; a stop is kept."
        ),
        ("GET", "/api/v1/self-tracking-studies/{study_id}/analysis"): (
            "Analyse only observations the account may read."
        ),
        ("GET", "/api/v1/self-tracking-studies/{study_id}/export"): (
            "Export only observations and event text the account may read."
        ),
        (
            "GET",
            "/api/v1/health-data/observations",
        ): "Filter typed reports and journal projections before applying the page limit.",
        (
            "GET",
            "/api/v1/health-data/observations/{observation_id}",
        ): "Hide an individual typed report or journal projection when restricted.",
        (
            "DELETE",
            "/api/v1/health-data/observations/{observation_id}",
        ): "Keep direct deletion available and disclose a journal owner only with permission.",
        (
            "GET",
            "/api/v1/health-data/today",
        ): "Daily totals include only permitted observations.",
        (
            "GET",
            "/api/v1/health-data/trends/{type_id}",
        ): "A trend can disclose a report through its sample size or direction.",
        (
            "DELETE",
            "/api/v1/health-data/consents/{consent_id}",
        ): "A source withdrawal receipt must omit hidden reports from its count.",
        (
            "GET",
            "/api/v1/schedule/week",
        ): "Weekly plans can reflect manually entered HRV, resting heart rate and steps.",
        (
            "POST",
            "/api/v1/therapy/mood/entry",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "GET",
            "/api/v1/therapy/mood/entries",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "GET",
            "/api/v1/therapy/mood/summary",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "POST",
            "/api/v1/therapy/assessments/{measure_id}/score",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "GET",
            "/api/v1/therapy/assessments/{measure_id}/progress",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "POST",
            "/api/v3/therapy/mood/entry",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "GET",
            "/api/v3/therapy/mood/entries/{path_user_id}",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "GET",
            "/api/v3/therapy/mood/summary/{path_user_id}",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "POST",
            "/api/v3/therapy/assessments/{measure_id}/score",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "GET",
            "/api/v3/therapy/assessments/{measure_id}/progress/{path_user_id}",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "GET",
            "/api/v1/therapy/profile",
        ): "Personal mood or questionnaire history, including profile responses.",
        (
            "PATCH",
            "/api/v1/therapy/profile",
        ): "Personal mood or questionnaire history, including profile responses.",
        ("POST", "/api/v1/therapy/interventions/recommend"): (
            "A supplied mood or context is personal even when the default is neutral."
        ),
        ("POST", "/api/v3/therapy/interventions/recommend"): (
            "The state and context mappings can contain personal reports."
        ),
        ("POST", "/api/v5/ai-content/session/{session_id}/complete"): (
            "Optional feedback can include personal levels and symptoms."
        ),
        **dict.fromkeys(
            _SLEEP_REPORTS,
            "Personal sleep stages, dream narratives or the morning reports within a plan.",
        ),
        **dict.fromkeys(
            _QUESTIONNAIRE_RESPONSES,
            "Personal answers in free-form mappings and history used to select a battery.",
        ),
        **dict.fromkeys(
            _WELLNESS_REPORTS,
            "Personal wellness levels in a named value, an open mapping or saved history.",
        ),
        ("POST", "/api/v1/voiceai/twin"): "Stress, focus and sleep levels are personal reports.",
        (
            "POST",
            "/api/v1/voiceai/twin/{path_user_id}",
        ): "Stress, focus and sleep levels are personal reports.",
        ("GET", "/api/v1/voiceai/twin"): "Uses the stored personal levels.",
        ("GET", "/api/v1/voiceai/twin/{path_user_id}"): "Uses the stored personal levels.",
        ("POST", "/api/v3/ai-voice/digital-twin/create"): _FREE_FORM,
        ("POST", "/api/v3/ai-voice/digital-twin/{twin_id}/recommend"): _FREE_FORM,
        ("POST", "/api/v1/closedloop/safety-flight"): (
            "the body is the worklet's sealed flight ring as a free-form dict, which the scan "
            "cannot see; the export is biometric data under RET-BIOMETRIC"
        ),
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
        ("POST", "/api/v1/fnirs/mapping/activation"): _FREE_FORM,
        ("POST", "/api/v1/fnirs/mapping/heatmap"): _FREE_FORM,
        ("POST", "/api/v1/fnirs/analyze/laterality"): "Left and right are hemispheric readings.",
        ("POST", "/api/v1/fnirs/analyze/activation"): "Baseline and current are cortical readings.",
        ("POST", "/api/v3/clinical/statistics/effect-size"): _SCORE_STATISTIC,
        ("POST", "/api/v3/clinical/statistics/t-test"): _SCORE_STATISTIC,
        ("POST", "/api/v3/clinical/statistics/responder-rate"): _SCORE_STATISTIC,
    }
)
"""Gated operations whose readings the field scan cannot see, with the reason.

An entry must also be in :data:`GATED`, and must not be one the scan sees, so the two lists
together pin every gated operation.
"""

_RESEARCH = (
    "Research tool whose data may belong to study participants rather than the caller; the "
    "basis is the study consent, which needs the owner's or DPO's decision."
)

_SOUND = "signal is a sound signal the cymatics view analyses, not a body reading."

_QUESTIONNAIRE = (
    "responses are a questionnaire's item answers, a self-report rather than a body reading."
)

_PF_STATELESS = (
    "A stateless transformation (an echo, an anonymisation or a format conversion) of a "
    "caller-supplied document that may hold readings; nothing is stored or linked to a person. "
    "Whether it needs PUR-BIOMETRIC is the owner's and DPO's decision."
)

_PF_BACKUP = (
    "A session's free-form data is kept as the caller's backup and may hold readings; "
    "whether a backup needs PUR-BIOMETRIC is the owner's and DPO's decision."
)

_PF_OFFLINE = (
    "A free-form offline payload for any resource type is stored as given and may hold "
    "readings; whether a device may queue readings, and under which choice, is the "
    "owner's and DPO's decision."
)

_PF_PATIENT = (
    "Clinician tool whose data belongs to a patient rather than the caller (wearable "
    "aggregates, session outcomes, an FHIR import payload, a baseline coherence and layer "
    "pattern); the basis is the clinical relationship, which needs the owner's or DPO's "
    "decision."
)

_FF_PROTOCOL_IR = (
    "The free-form part is the intervention IR's extension keys, part of a protocol package's "
    "description (channels, timing, coupling, policy references); registered candidates are "
    "stored as protocol options in the operator's scope. A protocol, not body readings."
)

_FF_CREDENTIAL = "The free-form field is a WebAuthn credential or assertion, not a body reading."

_FF_SETTINGS = (
    "The free-form fields are settings or preferences (branding, accessibility, language, "
    "scheduling, feature flags, device information), not body readings."
)

_FF_PROTOCOL = (
    "The free-form fields configure a protocol, session, render, project or shared "
    "programme (parameters, stages, phases, spatial and noise settings), not body "
    "readings."
)

_FF_CONVERSATION = (
    "The free-form field is conversational or generation context (a message's context, a "
    "template's variables), not body readings."
)

_FF_DEMOGRAPHICS = (
    "The free-form fields hold enrolment demographics, strata, study arms or sites, not "
    "body readings."
)

_FF_CRITERIA = (
    "The free-form fields define cohort, alert, escalation or challenge criteria, not "
    "body readings."
)

_FF_METADATA = (
    "The free-form field labels a non-body record (a delivery event, an evidence graph, a "
    "report, a usage event, a consent record, a notification payload), not body readings."
)

_FF_TRANSLATION = (
    "The free-form fields are translation variables or plural forms, not body readings."
)

_FF_SONIFICATION = (
    "The free-form fields carry astronomical source data and its transformations, not "
    "body readings."
)

_FF_MODEL = (
    "The free-form fields are model weights, metrics, or modality and layer weights, not "
    "body readings."
)

_FF_KEYS_ONLY = (
    "Only the keys of session_data are read and echoed; the values are discarded unread."
)

_FF_PURPOSE_GATED = (
    "Each field's value is stored only after its declared purpose authorises collection "
    "(require_processing_allowed); a biometric field must declare its own purpose."
)

_FF_IGNORED = "The payload is ignored by the engine."

_FF_SIMULATED = (
    "metadata is stored as a simulated EEG session's caller labels; the session's samples "
    "come from the simulated device, not from this body."
)

_FF_CONDITIONS = (
    "The free-form fields are declared health conditions, contraindications or a protocol "
    "configuration, not body readings; a health condition's basis is a separate question "
    "from PUR-BIOMETRIC."
)

_FF_GENETIC = (
    "variants are genetic variant metadata, not body readings; their special-category "
    "basis is the owner's and DPO's decision."
)

_FF_SESSION_STATE = (
    "state is a new session's own progress state; EVS reaches a session only through the "
    "PATCH route, where the score fields require the biometric choice."
)

_FF_FORECAST = "transits are astrological transits the caller supplies, not body readings."

PENDING: Mapping[Operation, str] = MappingProxyType(
    {
        ("POST", "/api/v1/mobile/healthkit/sync"): _PF_STATELESS,
        ("POST", "/api/v1/mobile/sync/batch"): _PF_OFFLINE,
        ("POST", "/api/v1/mobile/sync/queue"): _PF_OFFLINE,
        ("POST", "/api/v1/privacy/anonymize"): _PF_STATELESS,
        ("POST", "/api/v1/profile/export"): _PF_STATELESS,
        ("POST", "/api/v1/profiles/export"): _PF_STATELESS,
        ("POST", "/api/v1/sync/backup"): _PF_BACKUP,
        ("POST", "/api/v2/research-export/export"): _RESEARCH,
        ("POST", "/api/v3/clinical/participants/enroll"): _RESEARCH,
        ("POST", "/api/v3/cloud/backup"): _PF_BACKUP,
        ("POST", "/api/v3/data/outcomes"): _RESEARCH,
        ("POST", "/api/v3/research/participants/{participant_id}/data"): _RESEARCH,
        ("POST", "/api/v3/scip/import/wearable/sync"): _PF_PATIENT,
        ("POST", "/api/v3/scip/jobs/submit"): _PF_PATIENT,
        ("POST", "/api/v3/scip/patients"): _PF_PATIENT,
        ("POST", "/api/v3/sdk/patients/{patient_id}/sessions/complete"): _PF_PATIENT,
        ("PUT", "/api/v3/scip/patients/{patient_id}"): _PF_PATIENT,
        ("POST", "/api/v3/clinical-core/validate/eeg"): _RESEARCH,
        ("POST", "/api/v3/clinical-core/validate/hrv"): _RESEARCH,
    }
)
"""Operations that receive readings without checking the choice yet, with the reason."""

FREE_FORM_NOT_READINGS: Mapping[Operation, str] = MappingProxyType(
    {
        ("POST", "/api/v1/protocol-packages/rollback/v1-to-v0"): _FF_PROTOCOL_IR,
        ("POST", "/api/v1/protocol-packages/migrate/v0-to-v1"): _FF_PROTOCOL_IR,
        ("POST", "/api/v1/protocol-packages/compile"): _FF_PROTOCOL_IR,
        ("POST", "/api/v1/personalization/constraint-compile"): _FF_PROTOCOL_IR,
        ("POST", "/api/v1/personalization/constraint-candidates"): _FF_PROTOCOL_IR,
        ("PATCH", "/api/v1/auth/preferences"): _FF_SETTINGS,
        ("PATCH", "/api/v1/sdk/organizations/{org_id}/branding"): _FF_SETTINGS,
        ("PATCH", "/api/v1/tenants/{tenant_id}"): _FF_SETTINGS,
        ("PATCH", "/api/v3/i18n/accessibility/profiles/{profile_id}"): _FF_SETTINGS,
        ("POST", "/api/v1/advancedai/coach/chat"): _FF_CONVERSATION,
        ("POST", "/api/v1/arsis/preferences"): _FF_SETTINGS,
        ("POST", "/api/v1/audio/soundscape-library/build"): _FF_PROTOCOL,
        ("POST", "/api/v1/auth/passkeys/authentication/verify"): _FF_CREDENTIAL,
        ("POST", "/api/v1/auth/passkeys/recovery/verify"): _FF_CREDENTIAL,
        ("POST", "/api/v1/auth/passkeys/registration/options"): _FF_CREDENTIAL,
        ("POST", "/api/v1/auth/passkeys/registration/verify"): _FF_CREDENTIAL,
        ("POST", "/api/v1/auth/passkeys/signup/verify"): _FF_CREDENTIAL,
        ("POST", "/api/v1/body-profile/revisions"): _FF_PURPOSE_GATED,
        ("POST", "/api/v1/chakra/assessment"): (
            "Only seven symbolic domains are scored. Heart means connection here. "
            "No health scale, stored answers or physiological measurements."
        ),
        ("POST", "/api/v1/clinicalcert/trials/{trial_id}/enroll"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v1/clinicalvalidation/participants/enroll"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v1/community/marketplace/share"): _FF_PROTOCOL,
        ("POST", "/api/v1/community/sessions"): _FF_PROTOCOL,
        ("POST", "/api/v1/context-profile/events"): _FF_PURPOSE_GATED,
        ("POST", "/api/v1/cosmic/lab/explorations"): _FF_SONIFICATION,
        ("POST", "/api/v1/cosmic/sonification/compile"): _FF_SONIFICATION,
        ("POST", "/api/v1/delivery/receipts/{receipt_id}/events"): _FF_METADATA,
        ("POST", "/api/v1/evidence-graphs"): _FF_METADATA,
        ("POST", "/api/v1/evidence-graphs/{graph_id}/revisions"): _FF_METADATA,
        ("POST", "/api/v1/expansion/sessions/start"): _FF_PROTOCOL,
        ("POST", "/api/v1/hardwarev2/standalone-session"): _FF_PROTOCOL,
        ("POST", "/api/v1/i18n/profiles"): _FF_SETTINGS,
        ("POST", "/api/v1/immersive/sessions/start"): _FF_PROTOCOL,
        ("POST", "/api/v1/mobile/device/register"): _FF_SETTINGS,
        ("POST", "/api/v1/mobile/notifications/send"): _FF_METADATA,
        ("POST", "/api/v1/notifications/escalation"): _FF_CRITERIA,
        ("POST", "/api/v1/personalization/contraindications"): _FF_CONDITIONS,
        ("POST", "/api/v1/predictive/cohorts"): _FF_CRITERIA,
        ("POST", "/api/v1/protocolgen/blueprints"): _FF_PROTOCOL,
        ("POST", "/api/v1/protocolgen/templates"): _FF_PROTOCOL,
        ("POST", "/api/v1/protocols/sessions/start"): _FF_PROTOCOL,
        ("POST", "/api/v1/reporting/reports"): _FF_METADATA,
        ("POST", "/api/v1/sdk/organizations"): _FF_SETTINGS,
        ("POST", "/api/v1/sdk/organizations/{org_id}/usage"): _FF_METADATA,
        ("POST", "/api/v1/sdk/organizations/{org_id}/widgets"): _FF_SETTINGS,
        ("POST", "/api/v1/sessions"): _FF_SESSION_STATE,
        ("POST", "/api/v1/studio/projects"): _FF_PROTOCOL,
        ("POST", "/api/v1/sync/share"): _FF_PROTOCOL,
        ("POST", "/api/v1/voice/suggest"): _FF_IGNORED,
        ("POST", "/api/v2/arsis/preferences"): _FF_SETTINGS,
        ("POST", "/api/v2/cgp-enhanced/daily-forecast"): _FF_FORECAST,
        ("POST", "/api/v2/coach/preferences/update"): _FF_SETTINGS,
        ("POST", "/api/v2/eeg/session/start"): _FF_SIMULATED,
        ("POST", "/api/v2/gamma/safety-check"): _FF_CONDITIONS,
        ("POST", "/api/v2/gamma/session/start"): _FF_PROTOCOL,
        ("POST", "/api/v2/natural-language/process"): _FF_SETTINGS,
        ("POST", "/api/v2/phase14/session/start-custom"): _FF_PROTOCOL,
        ("POST", "/api/v2/research-export/consent/record"): _FF_METADATA,
        ("POST", "/api/v3/advanced-ai/coach/chat"): _FF_CONVERSATION,
        ("POST", "/api/v3/advanced-sleep/session"): _FF_PROTOCOL,
        ("POST", "/api/v3/ai-gen/generate"): _FF_CONVERSATION,
        ("POST", "/api/v3/ai-gen/generate/from-template"): _FF_CONVERSATION,
        ("POST", "/api/v3/ai-gen/templates"): _FF_PROTOCOL,
        ("POST", "/api/v3/clinical-cert/trials"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v3/clinical-cert/trials/{trial_id}/enroll"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v3/clinical-core/export"): _FF_KEYS_ONLY,
        ("POST", "/api/v3/clinical-expansion/session"): _FF_PROTOCOL,
        ("POST", "/api/v3/clinical/studies/create"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v3/cloud/protocols/share"): _FF_PROTOCOL,
        ("POST", "/api/v3/community/marketplace/share"): _FF_PROTOCOL,
        ("POST", "/api/v3/community/sessions"): _FF_PROTOCOL,
        ("POST", "/api/v3/federated/rounds/{round_id}/updates"): _FF_MODEL,
        ("POST", "/api/v3/gamification/achievements/check"): (
            "Rules use only session count, streak days and number of distinct families. "
            "Awards and credits retain no input mapping."
        ),
        ("POST", "/api/v3/gamification/challenges/create"): _FF_CRITERIA,
        ("POST", "/api/v3/gamification/challenges/{challenge_id}/progress"): (
            "Only the session count advances the challenge. The submitted mapping is discarded."
        ),
        ("POST", "/api/v3/global/regions"): _FF_SETTINGS,
        ("POST", "/api/v3/hardware-v2/standalone-session"): _FF_PROTOCOL,
        ("POST", "/api/v3/health-analytics/cohorts"): _FF_CRITERIA,
        ("POST", "/api/v3/i18n/accessibility/profiles"): _FF_SETTINGS,
        ("POST", "/api/v3/i18n/translate"): _FF_TRANSLATION,
        ("POST", "/api/v3/i18n/translations"): _FF_TRANSLATION,
        ("POST", "/api/v3/localization/accessibility/profile"): _FF_SETTINGS,
        ("POST", "/api/v3/localization/translate"): _FF_TRANSLATION,
        ("POST", "/api/v3/notifications/escalation"): _FF_CRITERIA,
        ("POST", "/api/v3/notifications/rules"): _FF_CRITERIA,
        ("POST", "/api/v3/research-core/study/{study_id}/participant/enroll"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v3/research/studies/{study_id}/participants"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v3/scip/cohorts"): _FF_CRITERIA,
        ("POST", "/api/v3/scip/import/genomic"): _FF_GENETIC,
        ("POST", "/api/v3/sdk/organizations/{org_id}/patients"): _FF_DEMOGRAPHICS,
        ("POST", "/api/v3/therapy/content/affirmation"): _FF_CONVERSATION,
        ("POST", "/quick-generate"): _FF_PROTOCOL,
        ("PUT", "/api/v1/cosmic/lab/explorations/{exploration_id}"): _FF_SONIFICATION,
        ("PUT", "/api/v1/schedule/preferences"): _FF_SETTINGS,
        ("PUT", "/api/v1/studio/projects/{project_id}"): _FF_PROTOCOL,
        ("PUT", "/api/v2/predictor/preferences"): _FF_SETTINGS,
        ("PUT", "/api/v3/global/regions/{region_id}"): _FF_SETTINGS,
        ("PUT", "/api/v3/localization/accessibility/profile/{path_user_id}"): _FF_SETTINGS,
        ("PUT", "/api/v3/tenant/tenants/{tenant_id}/settings"): _FF_SETTINGS,
    }
)
"""Operations whose body holds a free-form mapping that carries no readings, with the reason.

The scan cannot see inside a free-form mapping (a ``dict`` or ``Any`` body or field), so every
operation that has one must be gated (and seen by hand), pending, or listed here; a new route with
a free-form body is refused until someone classifies it.
"""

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
