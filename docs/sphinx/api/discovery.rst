.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Native signal contracts

Discovery API
=============

Cross-domain intelligence endpoints — cross-domain correlation
analysis, session readiness, dose-response modelling, washout tracking,
reproducibility, HRV-derived autonomic-state estimation.

All endpoints under ``/api/v1/discovery/``.


Session Readiness
-----------------

.. http:post:: /api/v1/discovery/readiness

   Compute pre-session readiness score (0–100) from contextual factors. A
   request that sets ``pre_hrv_rmssd`` carries a biometric reading and needs
   the explicit ``PUR-BIOMETRIC`` choice (403 ``privacy_choice_required``
   without it, since 2026-11-19); the other factors need no choice.

   **Request body (JSON):**

   .. list-table::
      :header-rows: 1

      * - Field
        - Type
        - Default
        - Description
      * - ``prior_sleep_quality``
        - float
        - 0
        - Previous night sleep quality (0–100)
      * - ``pre_hrv_rmssd``
        - float
        - 0
        - Pre-session HRV RMSSD in ms
      * - ``chronotype_alignment``
        - float
        - 1.0
        - How well current time matches user's chronotype (0–1)
      * - ``estimated_stress``
        - float
        - 0.5
        - Current stress level (0 = calm, 1 = maximal)
      * - ``days_since_last_session``
        - float
        - 7.0
        - Days since last entrainment session
      * - ``total_session_count``
        - int
        - 0
        - User's total session count
      * - ``hour_of_day``
        - int
        - 12
        - Current hour (0–23)

   **Response:**

   .. code-block:: json

      {
        "readiness_score": 72.5,
        "recommendation": "Good conditions — standard protocol recommended"
      }


Discovery Insights
------------------

.. http:get:: /api/v1/discovery/insights/{user_id}

   Run all discovery analyses for a user. Returns insights sorted by
   effect size (largest first).

   **Response:**

   .. code-block:: json

      {
        "insights": [
          {
            "dimension": "circadian_response",
            "title": "Time-of-day affects your entrainment",
            "description": "Best hour: 9:00 (avg EVS 75.0)...",
            "effect_size": 0.6,
            "confidence": 0.8,
            "sample_size": 40,
            "actionable": true,
            "recommendation": "Schedule sessions around 9:00",
            "data": {"best_hour": 9, "worst_hour": 21, "spread": 30.0}
          }
        ]
      }

   **Discovery dimensions:**

   1. ``spacing_effect`` — session interval × improvement correlation
   2. ``circadian_response`` — time-of-day × EVS surface
   3. ``hrv_stratification`` — pre-session HRV × outcome
   4. ``habituation`` — consecutive streak decline detection
   5. ``frequency_response`` — beat frequency band × EVS


Dose-Response Model
-------------------

.. http:post:: /api/v1/discovery/dose

   Record session response and duration as model-defined exposure units. The
   exponential projection is not pharmacokinetics and does not fit personal
   parameters.

   **Request:** ``{"evs_score": 70, "duration_min": 30}``

   **Response:** Observed ``cumulative_exposure_units`` and session count plus
   explicitly projected response units. Response ceiling, half-maximum exposure,
   decay rate and decay half-life are nested records labelled
   ``uncalibrated_population_prior`` with bounded, unquantified or undefined
   uncertainty. ``personal_parameter_fit_available`` is false.

.. http:get:: /api/v1/discovery/dose

   Get current dose-response state without adding a session.

.. http:get:: /api/v1/discovery/dose/prior-timing

   Return the population-prior decay interval as a scheduling hypothesis. The
   response explicitly states that it is not a personalised optimum. A legacy
   frontend URL containing a user id and ``optimal-timing`` is rewritten to
   this owner-scoped route but receives the same prior-labelled payload.


Reproducibility
---------------

.. http:post:: /api/v1/discovery/reproducibility

   Compute response consistency from repeated EVS scores.

   **Request:** ``{"evs_scores": [70, 72, 68, 71, 69]}``

   **Response:** ``{"coefficient": 0.97, "level": "excellent", "should_rotate": false}``


Autonomic-State Estimation (HRV)
---------------------------------

.. http:post:: /api/v1/discovery/polyvagal

   Estimate autonomic state from HRV (polyvagal-labelled thresholds; the
   underlying theory is scientifically debated). The readings are biometric,
   so the request needs the explicit ``PUR-BIOMETRIC`` choice (403
   ``privacy_choice_required`` without it, since 2026-11-19); nothing is kept.

   **Request:**

   .. code-block:: json

      {
        "rmssd_ms": 50.0,
        "hf_power": 0.3,
        "respiratory_rate": 14.0,
        "heart_rate_bpm": 65.0
      }

   **Response:**

   .. code-block:: json

      {
        "state": "ventral_vagal",
        "confidence": 0.85,
        "rmssd_ms": 50.0,
        "hf_power": 0.3,
        "respiratory_rate": 14.0,
        "rationale": "High RMSSD and HF power indicate ventral vagal state",
        "recommended_protocol": "focus"
      }


Washout Tracking
----------------

.. http:post:: /api/v1/discovery/washout/{user_id}/peak?peak_evs=80

   Set peak effect level after a session.

.. http:post:: /api/v1/discovery/washout/{user_id}/baseline

   Record a post-session baseline measurement.

   **Request:** ``{"measured_effect": 60, "hours_since_session": 2}``

.. http:get:: /api/v1/discovery/washout/{user_id}/remaining?hours_since=12

   Predict remaining effect at given hours since last session.


WebSocket Authentication
------------------------

All 10 WebSocket endpoints require token authentication via query
parameter::

   ws://host:8000/ws/evs?token=<HMAC_TOKEN>

The token is the same Bearer token used for REST endpoints (HMAC-SHA256
signed, 24h TTL). Connections without a valid token are immediately
closed with status 1008 (Policy Violation).

Authenticated endpoints: ``/ws/evs``, ``/ws/entrainment``, ``/ws/scpn``,
``/ws/closedloop``, ``/ws/cymatics``, ``/ws/ssgf``, ``/ws/devices``,
``/ws/notifications``, ``/ws/orchestrator``, ``/ws/group``.


PyO3 Bindings Reference
------------------------

Wave 2+3 Rust functions exposed to Python via ``fluctara_engine``:

.. list-table::
   :header-rows: 1

   * - Function
     - Signature
     - Returns
   * - ``py_permutation_entropy``
     - ``(signal, order=3, delay=1)``
     - ``float`` (0–1)
   * - ``py_phase_locking_value``
     - ``(eeg_phase, stimulus_phase)``
     - ``float`` (0–1)
   * - ``py_heart_brain_coherence``
     - ``(rr_intervals, eeg_alpha_power)``
     - ``float`` (0–1)
   * - ``py_classify_artifact``
     - ``(signal, sample_rate=256)``
     - ``str`` (Clean/Blink/Muscle/Movement)
   * - ``py_welch_psd``
     - ``(signal, sample_rate, segment_len=256, overlap=0.5)``
     - ``(list[float], list[float])``

Extended methods on ``RustEEGProcessor``:

- ``spectral_entropy(signal) -> float`` — FFT power-distribution entropy in bits
- ``spectral_slope(signal) -> float`` — 1/f power-law exponent

Native signal units, short-input behaviour and heuristic limitations are specified in :doc:`../architecture/signal-contracts`. Welch returns input-unit squared per Hz; PLV and heart-brain association require caller-owned alignment and do not establish entrainment or causation.

Native coupled-phase units, caller checks, state history and model-score limitations
are specified in :doc:`../architecture/physics-contracts`. These computation
results do not qualify the discovery API as a physiological measurement.
