.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
.. © Code 2020–2026 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Native signal contracts

Feature Reference
=================

Reference for the signal-processing, audio, entrainment and intelligence
features implemented across Fluctara. Each entry states the module, what
the feature does, its mathematical formulation where applicable, and the
peer-reviewed literature it is grounded in.

For exact signal units, input boundaries and model assumptions, see :doc:`../architecture/signal-contracts`.
Literature names describe research context; they do not qualify these implementations.
The wave/test counts below are a historical inventory, not a fresh coverage measurement.

.. contents:: Feature index
   :local:
   :depth: 2


Heun Stochastic Integrator
--------------------------

**Module:** ``fluctara-physics/upde.rs``

**What:** Uses Heun's predictor/corrector by default, with a legacy Euler
option. Evaluates current and Euler-predicted drift, averages them and
reuses the same additive noise increment.

**Mathematical formulation:**

.. math::

   \tilde{\theta}_n = \theta_n + a(\theta) \, dt + \sigma \, \Delta W_n

   \theta_n^{k+1} = \theta_n + \tfrac{1}{2}[a(\theta) + a(\tilde{\theta})] \, dt + \sigma \, \Delta W_n

where :math:`a(\theta) = \Omega_n + \sum_m K_{nm} \sin(\theta_m - \theta_n) + F \cos(\theta_n)`.

**Boundary:** Two drift evaluations change numerical approximation. Accuracy
depends on parameters, timestep and noise; selecting Heun supplies no universal
error-halving, strong-convergence or stability guarantee. See
:doc:`../architecture/physics-contracts` for units, caller validation and
RNG/state lifetime.

**Reference:** Kloeden & Platen, *Numerical Solution of Stochastic
Differential Equations*, Springer, 1992.

**Configuration:** ``use_heun: bool`` on ``UPDEStepper`` (default
``true``). Set ``false`` for legacy Euler-Maruyama.


Welch's Averaged Periodogram
-----------------------------

**Module:** ``fluctara-signal/fft.rs``

**What:** ``welch_psd()`` averages complete overlapping Hann-windowed segments
and returns input-unit squared per Hz. Rate must be positive finite;
use a power-of-two segment of at least four for nonzero window energy.

**Boundary:** Overlap changes segment dependence, so there is no fixed K-fold
variance guarantee. The EVS scorer uses one Hann-windowed FFT per window;
its raw bin values are not Welch density.

**Parameters:**

- ``segment_len``: FFT length per segment (must be power of 2)
- ``overlap_frac``: overlap between segments (standard: 0.5)
- Window function: symmetric Hann (fixed endpoint convention)

**Reference:** Welch, P.D. "The use of fast Fourier transform for the
estimation of power spectra," *IEEE Trans. Audio Electroacoustics*,
1967.


Non-linear HRV Metrics
-----------------------

**Module:** ``fluctara-signal/hrv.rs``

Two descriptive nonlinear metrics in ``HRVMetrics``:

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

This implementation uses power-of-two boxes, clamps the fitted slope to
0–2.5 and returns 1 when data or usable scales are insufficient. The value
alone does not classify healthy or pathological HRV.

**Reference:** Peng, C.-K. et al. "Quantification of scaling exponents
and crossover phenomena in nonstationary heartbeat time series,"
*Chaos*, 1995.


Chirped Binaural Beats
-----------------------

**Module:** ``fluctara-audio/binaural.rs``

Chirped synthesis sweeps the beat-frequency offset within each cycle. The
renderer floors the instantaneous right-channel offset at 0.1 Hz and integrates
floating-point phase. This signal construction does not establish habituation
prevention or a cortical response.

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

Human hearing sensitivity varies by frequency — at 40 phon a 100 Hz tone
needs 16.4 dB more level than a 1 kHz tone to sound equally loud, and a
4 kHz tone 13 dB less. ``iso226_compensation_db()`` returns that boost
(``SPL₄₀(f) − 40 dB``, interpolated in the ISO 226:2003 table), and
``relative_loudness_gains()`` turns it into a linear gain per carrier,
clamped to 0.1–3 and divided by the largest gain in the mix.

**Effect:** Carriers in a stereo mix are balanced against each other
without any carrier becoming louder than it would be uncompensated, but
altered cancellation can change the summed peak. This is not a clipping
guarantee or listener/device calibration. With a 100 Hz and a 1 kHz
carrier, 100 Hz keeps its level and 1 kHz is lowered by 9.5 dB (the 16.4 dB
boost is clamped to ×3). A single carrier is unchanged. Multichannel stems
are not compensated.

**Correction 2026-09-13:** before this date the mixer applied the opposite
sign as an absolute gain: low carriers were attenuated (100 Hz by 16.4 dB)
and 3–5 kHz carriers boosted to ×3, which clipped mixes such as
200 Hz + 4 kHz (peak 1.67).

**Reference:** ISO 226:2003, *Acoustics — Normal equal-loudness-level
contours*.


Stochastic Resonance Injection
-------------------------------

**Module:** ``fluctara-audio/noise.rs``

Adding low-level noise to a subthreshold signal can paradoxically
*enhance* its detection — a phenomenon called stochastic resonance.

``apply_stochastic_resonance()`` adds deterministic pink noise at an amplitude
of ``signal_rms × clamp(ratio, 0.1, 0.8)``. It does not measure an optimal
biological level, validate enhanced perception or limit the resulting peak.
The references describe the research concept, rather than qualification of
this implementation.

**Reference:** Benzi, R. et al. "The mechanism of stochastic
resonance," *Journal of Physics A*, 1981. Moss, F. et al. "Stochastic
resonance and sensory information processing," *Reviews of Modern
Physics*, 2004.


IAF-Relative Frequency Targeting
----------------------------------

**Module:** ``personalization/profile_builder.py``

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

``FrequencyController`` adjusts the beat frequency mid-session from
measured biometrics:

1. Measure HRV coherence (0–1) every 5 seconds
2. Compute error: ``target_coherence − measured``
3. PID controller with anti-windup → frequency delta
4. Clamp each PID step to ±2 Hz and the resulting beat to 0.5–40 Hz
5. Apply to beat frequency in real time

The same controller is also used by ``ClosedLoopCoordinator`` when the
Rust-backed rule engine emits an explicit frequency outcome
(``param_index = 0``). That keeps biometric PID adaptation and rule-driven
adaptation on one clamped, recorded path instead of maintaining a separate
inline coordinator clamp.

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

``AdverseEventTracker`` records adverse events — symptoms (headache,
dizziness, nausea, tinnitus), severity (mild/moderate/severe), and session
association. ``rate()`` computes event rate per N sessions and severity
distribution.

Critical for:

- Clinical trial credibility
- Safety monitoring at scale
- Regulatory compliance (FDA 510(k) if pursued)


Ultradian BRAC Attention Cycles
---------------------------------

**Module:** ``advancedai/suite.py``

Replaces Fliess biorhythm (23/28/33-day cycles, pseudoscience) with the
Basic Rest-Activity Cycle (BRAC, Kleitman 1982) — validated 90–120
minute attention cycles from wake time.

.. math::

   s(t) = 0.5 + 0.3 \cos\!\left(\frac{2\pi \cdot t_{min}}{100}\right) + 0.2 \cdot C(t)

where :math:`t_{min}` = minutes since wake, and :math:`C(t)` is a
circadian envelope peaking at wake+6h.

**Reference:** Kleitman, N. "Basic rest-activity cycle — 22 years
later," *Sleep*, 1982.


Wave 2: Advanced Signal Metrics
================================

Spectral Entropy — Power Distribution
-----------------------------------------

**Module:** ``fluctara-signal/eeg.rs``

Shannon entropy in bits of all normalised FFT bin powers. Zero/nonpositive
total returns zero. It describes the power distribution and is not a
consciousness, anaesthesia-depth or entrainment measurement.

.. math::

   H_s = -\sum_{k} p_k \log_2 p_k, \quad p_k = \frac{P(f_k)}{\sum_j P(f_j)}

**Reference:** Viertio-Oja, H. et al. "Description of the Entropy
algorithm as applied in the Datex-Ohmeda S/5 Entropy Module,"
*Acta Anaesthesiologica Scandinavica*, 2004.


Permutation Entropy — Ordinal Complexity
------------------------------------------

**Module:** ``fluctara-signal/eeg.rs``

Counts ordinal patterns in time series and computes Shannon entropy
of their distribution. More robust than spectral entropy to noise
and amplitude scaling (Bandt & Pompe 2002).

.. math::

   H_p = -\sum_{\pi} p(\pi) \ln p(\pi) \bigg/ \ln(m!)

where :math:`\pi` are ordinal patterns of order m, normalised to [0, 1].

**Reference:** Bandt, C. & Pompe, B. "Permutation entropy: A natural
complexity measure for time series," *Physical Review Letters*, 2002.


1/f Spectral Slope — Power-Law Exponent
-----------------------------------------

**Module:** ``fluctara-signal/eeg.rs``

Log-log regression over inclusive 1–40 Hz with power>1e-30. Fewer than
three bins or a near-singular regression returns the sentinel −1, not a
measured healthy baseline. No periodic-peak separation or entrainment
conclusion is supplied.

**Reference:** Voytek, B. et al. "Age-related changes in 1/f neural
electrophysiological noise," *Journal of Neuroscience*, 2015.


Phase-Locking Value (PLV)
---------------------------

**Module:** ``fluctara-signal/coherence.rs``

Circular mean of phase differences between EEG and stimulus:

.. math::

   \text{PLV} = \left| \frac{1}{N} \sum_{t=1}^{N} e^{i(\phi_{EEG}(t) - \phi_{stim}(t))} \right|

For finite aligned phase samples, constant phase offset gives PLV=1;
a balanced circular mean gives zero. PLV uses the common prefix and does
not establish clock alignment, stimulus delivery, causal direction or
entrainment.

**Reference:** Lachaux, J.-P. et al. "Measuring phase synchrony in
brain signals," *Human Brain Mapping*, 1999.


Respiratory Sinus Arrhythmia (RSA)
------------------------------------

**Module:** ``fluctara-signal/hrv.rs``

Here RSA is sample SD in ms after linear 4 Hz RR resampling and
forward/backward 0.15–0.40 Hz filtering. It returns zero below 20 intervals
or 32 uniform samples. No respiration signal is acquired, so this field
is not a direct vagal-tone readout.

**Reference:** Porges, S.W. "The polyvagal perspective,"
*Biological Psychology*, 2007.


Multi-Type EEG Artifact Classifier
-------------------------------------

**Module:** ``fluctara-signal/eeg.rs``

Classifies EEG segments as Clean, Blink, Muscle, or Movement:

- **Blink:** >100 µV peak-to-peak + >60% low-frequency (<4 Hz) power
- **Muscle:** >50 µV + >40% high-frequency (>30 Hz) power
- **Movement:** an adjacent-sample step that is an outlier among the window's own steps — robust z-score > 8 (deviation from the median step over 1.4826 × the median absolute deviation), unit- and rate-free, so clean rhythms of any amplitude are not flagged (until 2026-11-26: a fixed >500 µV/s slope, which flagged any clean 10 Hz alpha of 8 µV or more)
- **Clean:** none of the above


Movement has priority. Below 32 samples or at non-radix-2 lengths, the remaining classifier uses only peak-to-peak>150 µV for Blink. Empty data is Clean; spectral Blink uses inclusive 0.5–4 Hz and Muscle inclusive 30–100 Hz. Clean means no rule triggered, not qualified acquisition.

Wave 2: Domain Intelligence
============================

Population-Prior Exposure Projection
------------------------------------

**Module:** ``intelligence/dose_response.py``

.. math::

   R(t) = R_{max} \cdot \left(1 - e^{-D/D_{50}}\right) \cdot e^{-\lambda(t - t_{last})}

where D is model-defined exposure (observed response score × duration), and
D₅₀, Rmax, and λ are unfitted population-prior parameters. The implementation
labels their uncertainty as bounded, unquantified, or undefined and labels R(t)
as a projection. It does not estimate personal pharmacokinetics, efficacy,
ceiling, half-life, or optimal timing.

Early-versus-recent response comparison is exposed as an uncontrolled
carryover diagnostic. A reduced recent mean may reflect context, adherence,
noise, regression to the mean, habituation, or carryover; it is not a causal
tolerance result.


Washout Period Tracker
------------------------

**Module:** ``intelligence/washout.py``

Estimates personal entrainment half-life from post-session baseline
decay measurements using log-linear regression.

This observation-fitted washout estimate is separate from the exposure
projection's unfitted population-prior decay interval.


Reproducibility Coefficient
------------------------------

**Module:** ``intelligence/reproducibility.py``

Inverted coefficient of variation: R = 1 − CV. Range 0–1 where 1 =
perfectly consistent response. Recommends protocol rotation when R < 0.4.


HRV-derived autonomic-state estimation
----------------------------------------

**Module:** ``protocols/polyvagal.py``

Three-state autonomic estimate from HRV thresholds:

- **Ventral vagal** (social engagement): RMSSD > 30 ms, HF > 0.15
- **Sympathetic** (fight/flight): RMSSD < 25 ms
- **Dorsal vagal** (freeze): RMSSD < 12 ms + bradycardia

The state labels follow the polyvagal frame, but the estimate is defined
by the HRV thresholds above, not by the theory. Polyvagal Theory is
scientifically debated — treat the labels as HRV-derived autonomic-state
estimates, not a validated neurophysiological readout.

**Reference:** Porges, S.W. *The Polyvagal Theory*, Norton, 2011.


Sleep Debt Accumulator
------------------------

**Module:** ``sleep/suite.py``

Borbély two-process inspired tracker. Deficits accumulate, recovery
is partial (70% of surplus sleep counts). Adjusts entrainment
intensity for sleep-deprived users.


Neural Efficiency Index
-------------------------

**Module:** ``intelligence/effectiveness.py``

.. math::

   \text{NEI} = \frac{\text{EVS}}{P_{rms} \times (t / 60)} \times 10

Higher = user needs less stimulus for same effect. Tracks learning
progression over sessions.


Wave 3: Cross-Domain Discovery
================================

Insight Discovery
------------------

**Module:** ``intelligence/discovery.py``

Automated cross-domain correlation analysis across five dimensions
simultaneously:

1. **Session spacing × benefit** — applies learning science's spacing
   effect (Cepeda et al. 2006) to entrainment. Finds optimal
   inter-session interval per user.

2. **Time-of-day × EVS response** — builds per-user circadian
   entrainment acrophase. Fits hour → EVS surface to find peak and
   trough times.

3. **Pre-session HRV × outcome** — stratifies dose-response by
   autonomic baseline. Tests if vagal tone gates entrainment
   effectiveness (Thayer & Lane 2000).

4. **Streak habituation** — detects declining EVS within consecutive
   session streaks. Recommends rest days when cortical following
   response decays.

5. **Frequency response** — identifies user's best-responding
   brainwave band. Maps beat_hz → EVS to find personal sweet spot.

Each analysis yields a ``DiscoveryInsight`` with:

- ``effect_size`` (Pearson r or Cohen's d)
- ``confidence`` (sample-size-adjusted 0–1)
- ``actionable`` flag
- ``recommendation`` (natural language)


Session Context Model
-----------------------

**Module:** ``intelligence/session_context.py``

Pre-session readiness score (0–100) from six weighted dimensions:

.. list-table::
   :header-rows: 1

   * - Dimension
     - Weight
     - Source
   * - Sleep quality
     - 25%
     - Prior night wearable data
   * - HRV baseline
     - 20%
     - Pre-session RMSSD
   * - Circadian alignment
     - 20%
     - Chronotype × current hour
   * - Stress level
     - 15%
     - Inverse relationship
   * - Session spacing
     - 10%
     - Gaussian around 36h optimum
   * - Experience
     - 10%
     - Logarithmic learning curve

Readiness score maps to five recommendation tiers from "Excellent
conditions" through "Not recommended — significant fatigue detected."


Heart-Brain Coherence
-----------------------

**Module:** ``fluctara-signal/coherence.rs``

A descriptive maximum absolute Pearson association between aligned RR and
alpha-power series. It does not perform resampling, significance correction
or establish physiological/causal coupling.

Computes both concurrent and lagged (1–3 sample) Pearson correlations
between RR interval series and alpha power time series. Returns the
maximum absolute correlation as the coherence index (0–1).

.. math::

   \text{HBC} = \max\!\left(|r_{0}|,\, \max_{\tau=1}^{3} |r_{\tau}|\right)

where :math:`r_{\tau} = \text{Pearson}(\text{RR}[:-\tau],\, \alpha[\tau:])`.

**Reference:** Park, H.-D. et al. "Spontaneous fluctuations in neural
responses to heartbeats predict visual detection," *Nature
Neuroscience*, 2014.


Summary: Feature Count by Wave
================================

.. list-table::
   :header-rows: 1

   * - Wave
     - Features
     - Rust
     - Python
     - Tests
   * - Wave 1
     - 11
     - Heun, Welch, SampEn, DFA, Chirped, ISO 226, Stochastic Resonance
     - IAF-relative, Closed-loop PID, Sigmoid, Adverse events, Ultradian
     - 46 Rust + 22 Python
   * - Wave 2
     - 12
     - Spectral entropy, Permutation entropy, 1/f slope, PLV, RSA, Artifact classifier
     - Dose-response, Washout, Reproducibility, Polyvagal, Sleep debt, Neural efficiency
     - 22 Rust + 27 Python
   * - Wave 3
     - 3
     - Heart-Brain Coherence
     - Discovery Engine, Session Context
     - 4 Rust + 12 Python
   * - **Total**
     - **27**
     - 14 Rust features
     - 13 Python features
     - **~135 new tests**
