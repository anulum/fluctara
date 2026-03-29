Unprecedented Features
=====================

Features present in Fluctara that exist in no competing consumer audio
entrainment product. Each is either absent from the commercial landscape
(Brain.fm, NeoRhythm, Muse, Endel) or exists only in research
laboratories.

.. contents:: Feature index
   :local:
   :depth: 2


Heun Stochastic Integrator
--------------------------

**Module:** ``fluctara-physics/upde.rs``

**What:** Replaces Euler-Maruyama (O(√dt) strong convergence) with
Heun's stochastic trapezoidal scheme (O(dt)). Evaluates drift at both
the current and Euler-predicted points, averages them, then adds the
noise increment.

**Mathematical formulation:**

.. math::

   \tilde{\theta}_n = \theta_n + a(\theta) \, dt + \sigma \, \Delta W_n

   \theta_n^{k+1} = \theta_n + \tfrac{1}{2}[a(\theta) + a(\tilde{\theta})] \, dt + \sigma \, \Delta W_n

where :math:`a(\theta) = \Omega_n + \sum_m K_{nm} \sin(\theta_m - \theta_n) + F \cos(\theta_n)`.

**Why it matters:** The nonlinear drift term :math:`F \cos(\theta_n)`
makes Euler-Maruyama inaccurate at larger timesteps. Heun halves the
integration error for the same dt, enabling either better accuracy or
larger steps for the same error budget.

**Reference:** Kloeden & Platen, *Numerical Solution of Stochastic
Differential Equations*, Springer, 1992.

**Configuration:** ``use_heun: bool`` on ``UPDEStepper`` (default
``true``). Set ``false`` for legacy Euler-Maruyama.


Welch's Averaged Periodogram
-----------------------------

**Module:** ``fluctara-signal/fft.rs``

**What:** ``welch_psd()`` computes power spectral density by averaging
overlapping windowed FFT segments. Reduces spectral variance by a factor
of approximately K (the number of segments).

**Why it matters:** The EVS engine scores entrainment by comparing
spectral power in target vs baseline bands. A single-window FFT has high
variance — Welch gives reliable estimates with 3-7× lower variance.

**Parameters:**

- ``segment_len``: FFT length per segment (must be power of 2)
- ``overlap_frac``: overlap between segments (standard: 0.5)
- Window function: Hanning (hardcoded; optimal for spectral leakage)

**Reference:** Welch, P.D. "The use of fast Fourier transform for the
estimation of power spectra," *IEEE Trans. Audio Electroacoustics*,
1967.


Non-linear HRV Metrics
-----------------------

**Module:** ``fluctara-signal/hrv.rs``

Two research-grade metrics added to ``HRVMetrics``:

Sample Entropy (SampEn)
^^^^^^^^^^^^^^^^^^^^^^^

Quantifies irregularity of RR intervals. Lower values indicate more
regular (less complex) dynamics. Computed with embedding dimension
m=2 and tolerance r=0.2×SDNN.

.. math::

   \text{SampEn}(m, r, N) = -\ln \frac{A}{B}

where A = number of template matches of length m+1, B = matches of
length m.

**Reference:** Richman, J.S. & Moorman, J.R. "Physiological time-series
analysis using approximate entropy and sample entropy," *American
Journal of Physiology*, 2000.

DFA Scaling Exponent (α)
^^^^^^^^^^^^^^^^^^^^^^^^

Detrended Fluctuation Analysis measures fractal scaling structure.

- α ≈ 0.5: uncorrelated (white noise-like)
- α ≈ 1.0: fractal (healthy HRV)
- α > 1.5: strongly correlated (pathological)

**Reference:** Peng, C.-K. et al. "Quantification of scaling exponents
and crossover phenomena in nonstationary heartbeat time series,"
*Chaos*, 1995.


Chirped Binaural Beats
-----------------------

**Module:** ``fluctara-audio/binaural.rs``

Static binaural beats at fixed frequency cause cortical habituation —
the brain stops responding after minutes. Chirped beats sweep the beat
frequency within each cycle, maintaining cortical following response.

**Modes:**

- ``ChirpMode::Linear`` — sawtooth sweep from (beat−depth) to
  (beat+depth)
- ``ChirpMode::Sinusoidal`` — smooth sinusoidal modulation around beat

**Parameters:**

- ``chirp_depth_hz``: ±deviation from centre frequency
- ``chirp_period_s``: duration of one full sweep cycle

**Reference:** Schwarz, D.W.F. & Taylor, P. "Human auditory steady
state responses to binaural and monaural beats," *Clinical
Neurophysiology*, 2005.


ISO 226 Equal-Loudness Normalisation
--------------------------------------

**Module:** ``fluctara-audio/mixer.rs``

Human hearing sensitivity varies dramatically by frequency — a 100 Hz
carrier at 70 dB SPL sounds much quieter than a 3 kHz carrier at the
same level. The ``iso226_compensation_db()`` function applies the
ISO 226:2003 equal-loudness contour (40 phon reference) to normalise
perceived loudness across all carriers.

**Effect:** Low carriers (100 Hz) are boosted ~16 dB, high carriers
(4 kHz) are attenuated ~13 dB.

**Reference:** ISO 226:2003, *Acoustics — Normal equal-loudness-level
contours*.


Stochastic Resonance Injection
-------------------------------

**Module:** ``fluctara-audio/noise.rs``

Adding low-level noise to a subthreshold signal can paradoxically
*enhance* its detection — a phenomenon called stochastic resonance.

``apply_stochastic_resonance()`` adds pink noise at an amplitude of
``signal_rms × ratio`` (optimal range 0.2–0.5). This enhances neural
oscillation detection during entrainment.

**Reference:** Benzi, R. et al. "The mechanism of stochastic
resonance," *Journal of Physics A*, 1981. Moss, F. et al. "Stochastic
resonance and sensory information processing," *Reviews of Modern
Physics*, 2004.


IAF-Relative Frequency Targeting
----------------------------------

**Module:** ``personalization/engine.py``

Standard entrainment uses fixed frequencies (e.g., 10 Hz for
relaxation). Individual Alpha Frequency (IAF) varies 8–13 Hz between
people. IAF-relative targeting computes:

.. math::

   \text{beat\_hz} = \text{IAF} \times \text{factor}(\text{intent})

Factors (Klimesch 1999):

- Relaxation: 0.9×IAF (lower alpha)
- Focus: 1.2×IAF (upper alpha / low beta)
- Sleep: 0.25×IAF (deep delta)
- Creativity: 0.7×IAF (theta)
- Meditation: 0.8×IAF (mid-theta)
- Energy: 1.5×IAF (beta)

**Reference:** Klimesch, W. "EEG alpha and theta oscillations reflect
cognitive and memory performance," *Brain Research Reviews*, 1999.


Real-Time Closed-Loop Frequency Adaptation
--------------------------------------------

**Module:** ``closedloop/frequency_controller.py``

No consumer entrainment product adjusts frequency mid-session from
measured biometrics. ``FrequencyController`` implements:

1. Measure HRV coherence (0–1) every 5 seconds
2. Compute error: ``target_coherence − measured``
3. PID controller with anti-windup → frequency delta
4. Clamp to ±2 Hz max adjustment
5. Apply to beat frequency in real time

**PID parameters:** Kp=1.5, Ki=0.1, Kd=0.3 (tuned for 5s update
interval on 8–14 Hz carriers).


Sigmoid Phase Transitions
--------------------------

**Module:** ``fluctara-entrainment/phase.rs``

Linear frequency transitions between protocol phases are perceptually
jarring. The logistic sigmoid:

.. math::

   f(t) = \frac{1}{1 + e^{-k(t - 0.5)}}

produces S-shaped ramps that are perceived as natural. Parameter ``k``
(steepness) controls sharpness: 6 = gentle, 12 = sharp.


Adverse Event Tracking
-----------------------

**Module:** ``clinical/outcomes.py``

No entrainment platform tracks adverse events. ``AdverseEventTracker``
records symptoms (headache, dizziness, nausea, tinnitus), severity
(mild/moderate/severe), and session association. ``rate()`` computes
event rate per N sessions and severity distribution.

Critical for:

- Clinical trial credibility
- Safety monitoring at scale
- Regulatory compliance (FDA 510(k) if pursued)


Ultradian BRAC Attention Cycles
---------------------------------

**Module:** ``advancedai/engine.py``

Replaces Fliess biorhythm (23/28/33-day cycles, pseudoscience) with the
Basic Rest-Activity Cycle (BRAC, Kleitman 1982) — validated 90–120
minute attention cycles from wake time.

.. math::

   s(t) = 0.5 + 0.3 \cos\!\left(\frac{2\pi \cdot t_{min}}{100}\right) + 0.2 \cdot C(t)

where :math:`t_{min}` = minutes since wake, and :math:`C(t)` is a
circadian envelope peaking at wake+6h.

**Reference:** Kleitman, N. "Basic rest-activity cycle — 22 years
later," *Sleep*, 1982.
