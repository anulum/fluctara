.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Discovery API contracts

Discovery API
=============

Discovery combines per-account records with stateless calculators.

Authenticate every request. The token selects the account. The server
returns HTTP 422 for invalid numeric inputs. Supply finite numbers.
The largest calendar interval is 3,652,059 days, expressed in the unit
of each field. This bounds the arithmetic even for very large inputs.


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

   Use nonnegative RMSSD, elapsed days and session counts. The sleep,
   alignment, stress and hour ranges above are inclusive. Explicit zero
   RMSSD still requires consent. Omission uses the default.

   Send ``{}`` to get a ``readiness_score`` of 50.0 and the ``recommendation``
   ``Suboptimal — consider lower intensity or shorter duration``.
   These labels describe a heuristic calculation.

Discovery Insights
------------------

.. http:get:: /api/v1/discovery/insights

   The process-local miner filters its records by the authenticated subject
   and sorts findings by absolute effect size. With fewer than ten records,
   the ``insights`` array contains one ``insufficient_data`` entry with the
   available ``sample_size`` and ``actionable`` set to false. Recording a dose
   alone does not populate this miner.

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

   Use an EVS score from 0 to 100 and a positive duration in minutes.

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

   Use EVS scores from 0 to 100. Fewer than three scores yield a zero
   coefficient. The rotation flag uses the unrounded coefficient.

   **Request:** ``{"evs_scores": [70, 72, 68, 71, 69]}``

   **Response:** ``{"coefficient": 0.9774, "level": "excellent", "should_rotate": false}``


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
        "confidence": 0.8333333333333333,
        "rmssd_ms": 50.0,
        "hf_power": 0.3,
        "respiratory_rate": 14.0,
        "rationale": "High RMSSD and HF power indicate ventral vagal (social engagement) state",
        "recommended_protocol": "focus"
      }


Washout Tracking
----------------

The tracker belongs to the authenticated account. Both route families
use the same durable record. A user identifier in the path serves only
as a compatibility label. Use the shorter paths for new integrations.

.. http:post:: /api/v1/discovery/washout/peak

   EVS dose, reproducibility, washout peak and baseline submissions require ``PUR-BIOMETRIC``.
   Withdrawal clears the dose model and washout history for the signed-in account.

   Send a finite, nonnegative peak in the JSON request body, for example ``{"peak_evs": 80}``.
   Both paths require this body. Keep measurements out of URLs and access logs.

.. http:post:: /api/v1/discovery/washout/baseline

   Post ``{"measured_effect": 40, "hours_since_session": 2}`` and then
   ``{"measured_effect": 20, "hours_since_session": 4}``. Both values must be
   nonnegative. The first response on a fresh tracker has a null
   ``half_life_hours``. The second gives 2.0 hours for this example. The fit
   uses positive elapsed times and positive measurements below the peak.

.. http:get:: /api/v1/discovery/washout/remaining

   Set the nonnegative ``hours_since`` query parameter, which defaults to
   zero. At ``hours_since=6`` the example gives ``{"effect_remaining": 10.0}``.
   Without a usable decay estimate the tracker returns zero.

.. http:post:: /api/v1/discovery/washout/{user_id}/peak

   Set the caller’s reference peak using the same query parameters.

.. http:post:: /api/v1/discovery/washout/{user_id}/baseline

   Append an observation to the caller’s tracker using the same JSON body.

.. http:get:: /api/v1/discovery/washout/{user_id}/remaining

   Read the caller’s projection for the specified elapsed hours.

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
