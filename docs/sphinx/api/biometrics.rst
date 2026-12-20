Biometrics & Closed-Loop Control
=================================

**Module:** ``src/fluctara/api/v1/biometrics.py``
**Prefix:** ``/api/v1/biometrics``

The biometrics API processes real-time physiological signals — HRV from
R-R interval streams and EEG from raw voltage arrays — and exposes a
closed-loop adaptation controller that adjusts entrainment parameters
based on incoming metrics. All signal processing is delegated to the
Rust ``BiometricsAnalyzer`` and ``ClosedLoopController`` via PyO3; endpoints
return HTTP 503 when the Rust backend is unavailable.

Every signed-in account has its own HRV buffer and closed-loop controller,
held in server memory under the same bounds as the EVS scorer (1024 accounts,
30 minutes idle); one account's R-R intervals or loop commands never change
another account's analysis or loop state. Withdrawing ``PUR-BIOMETRIC``
(``POST /api/v1/privacy/consent/withdraw/PUR-BIOMETRIC``) drops both, so the
next request starts from an empty buffer and a loop in its first state.

**Biometric choice.** ``/hrv/add``, ``/eeg/band_powers``,
``/eeg/peak_frequency``, ``/eeg/artifact_check``, ``/coherence`` and
``/loop/adapt`` receive heart or brain readings, so they need the explicit
``PUR-BIOMETRIC`` choice: without it they answer 403
``privacy_choice_required`` (since 2026-11-22 for the first five).
``/demo/step`` makes its own synthetic signal and needs no choice.

**Decisions across workers.** Each worker checks the current biometric
decision before using live data and again before returning a result. After
withdrawal, the next request on another worker discards its old R-R buffer
and controller. Renewing consent starts a new window. An empty
``/hrv/analyze`` response reports ``insufficient_data`` and a buffer
length of zero. The loop returns to its initial state. If the decision
changes during processing the API discards the result and returns HTTP 403
with the denial reason or ``choice_changed`` after renewal. The synthetic
demonstration buffer is independent.

**HRV metrics.** LF (``[0.04, 0.15)`` Hz) and HF (``[0.15, 0.40]`` Hz) power
come from a 4 Hz tachogram of the buffered intervals that is centred,
Hann-windowed over the recording, zero-padded, and normalised with one-sided
Hann-window energy (``c_k * |X[k]|² / (sum(Hann²) * N_fft)``) so total spectral
power conserves tachogram variance (``ms²``) independently of zero-padding and
the ``0.15 Hz`` boundary bin is counted once (in HF). **Scale note (since
2026-12-04):** absolute ``lf_power`` and ``hf_power`` in ``ms²`` are about
``16/3`` (~``5.33×``) higher than under the earlier uncompensated two-sided
scaling (so readings recorded before 2026-12-04 are about ``5.3×`` lower and
should not be compared directly without rescaling); ``lf_hf_ratio``,
``rmssd_ms``, ``sdnn_ms``, stress/recovery indices, and HRV state
classification are unaffected. Each analysis also returns ``psd_scale``,
currently ``parseval_one_sided_hann_v2``, which names this scale: keep it
with any ``lf_power`` or ``hf_power`` you store, and treat values that have
no ``psd_scale`` as the earlier scale.

In Python, ``BiometricsAnalyzer(eeg_sample_rate=256.0, eeg_window=256)``
and ``RustEEGProcessor(sample_rate=256.0, window_size=256)`` require a finite
positive rate in Hz and a power-of-two sample count starting at one.
Invalid rates and unsupported window sizes raise ``ValueError``. The 64–4096 Hz
range applies to per-call overrides.

Endpoints
---------

.. list-table::
   :header-rows: 1
   :widths: 10 25 20 45

   * - Method
     - Path
     - Request Model
     - Description
   * - POST
     - ``/hrv/add``
     - ``RRIntervalRequest``
     - Append a single R-R interval (in milliseconds) to the internal
       HRV buffer. Returns the current buffer length.
   * - GET
     - ``/hrv/analyze``
     - —
     - Run HRV analysis on the accumulated R-R buffer. Returns time-
       and frequency-domain metrics (RMSSD, SDNN, LF/HF ratio, etc.)
       or ``{"status": "insufficient_data"}`` when the buffer is too
       short.
   * - POST
     - ``/eeg/band_powers``
     - ``EEGSpectralRequest``
     - Compute absolute band powers of delta, theta, alpha, beta and gamma,
       the overlapping SMR sub-band, and the dominant band, from a raw EEG
       signal array at an optional ``sample_rate`` (64–4 096 Hz; defaults to
       256 Hz).
   * - POST
     - ``/eeg/peak_frequency``
     - ``EEGSpectralRequest``
     - Detect the dominant spectral peak in the EEG signal at an optional
       ``sample_rate`` (64–4 096 Hz; defaults to 256 Hz). Returns
       ``{"peak_hz": <float>}``.
   * - POST
     - ``/eeg/artifact_check``
     - ``EEGSignalRequest``
     - Run artifact detection on the EEG signal. Returns
       ``{"has_artifact": true|false}``.
   * - POST
     - ``/coherence``
     - ``CoherenceRequest``
     - Compute a cross-modality coherence index between an HRV signal
       and an EEG signal. Returns ``{"coherence_index": <float>}``.
   * - POST
     - ``/demo/step``
     - ``DemoStepRequest``
     - One step of the demonstration lab: the server makes a synthetic R-R
       interval and a 256-sample EEG window from ``coherence`` (0–1),
       ``step`` (from 1) and ``brain_hz``, adds the interval to the caller's
       demonstration buffer (emptied first with ``restart``), and returns
       ``source: "synthetic"``, ``rr_ms``, ``buffer_len``, ``hrv`` (or
       ``null`` while too short), ``band_powers``, ``peak_hz`` and
       ``has_artifact``. It takes no reading (any other field is a 422),
       needs no choice, and never touches the caller's own HRV buffer
       (since 2026-11-22).
   * - GET
     - ``/loop/state``
     - —
     - Return the current state of the closed-loop controller
       (e.g. ``idle``, ``running``, ``stopped``).
   * - POST
     - ``/loop/start``
     - —
     - Start the closed-loop controller. Returns the new state.
   * - POST
     - ``/loop/stop``
     - —
     - Stop the closed-loop controller. Returns the new state.
   * - POST
     - ``/loop/adapt``
     - ``AdaptationRequest``
     - Evaluate adaptation rules against the supplied metric vector and
       elapsed time. Returns a list of adaptation outcomes
       (parameter adjustments the entrainment engine should apply). The
       metrics are biometric, so it needs the explicit ``PUR-BIOMETRIC``
       choice (403 ``privacy_choice_required`` without it, since
       2026-11-21).

Request Models
--------------

**RRIntervalRequest:**

.. code-block:: json

   {
     "rr_ms": 850.0
   }

``rr_ms`` must be between 200.0 and 2500.0 ms (validated server-side).

**EEGSignalRequest:**

.. code-block:: json

   {
     "signal": [0.12, -0.05, 0.33, "... 64–65 536 floats ..."]
   }

The ``signal`` array must contain between 64 and 65 536 floating-point
voltage samples.

**EEGSpectralRequest:**

.. code-block:: json

   {
     "signal": [0.12, -0.05, 0.33, "... 64–65 536 floats ..."],
     "sample_rate": 250.0
   }

Extends ``EEGSignalRequest`` with an optional finite ``sample_rate`` in hertz
(64–4 096 Hz; defaults to 256 Hz when omitted or ``null``). The ``signal``
length must cover at least one spectral window for the chosen rate (256 samples
when omitted, or the next power of two at or above ``sample_rate``); shorter
inputs return HTTP 422.

**CoherenceRequest:**

.. code-block:: json

   {
     "hrv_signal": [820.0, 835.0, 810.0, 850.0],
     "eeg_signal": [0.12, -0.05, 0.33, 0.21]
   }

Each array holds 4 to 65 536 finite values.

**AdaptationRequest:**

.. code-block:: json

   {
     "metrics": [0.72, 0.45, 0.88],
     "time_s": 120.0
   }

``metrics`` accepts 1–16 floats representing the current biometric
feature vector. ``time_s`` is the elapsed session time (defaults to 0).
