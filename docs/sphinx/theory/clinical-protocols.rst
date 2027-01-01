.. SPDX-License-Identifier: AGPL-3.0-or-later
.. Commercial license available
.. © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
.. © Code 2020–2027 Miroslav Šotek. All rights reserved.
.. ORCID: 0009-0009-3560-0851
.. Contact: www.anulum.li | protoscience@anulum.li
.. Fluctara — Clinical protocol signals and measurements

Clinical Protocols
==================

Fluctara exposes a protocol catalogue, audio generators and measurement
tools. This page distinguishes what each request produces from the research
that motivated it. Generating a file provides no evidence of a clinical
effect in a listener.

The four WAV generators below use ``duration_s`` in seconds. They default
to 30 seconds and accept a positive duration up to 3,600 seconds.
A catalogue entry can describe a longer session in minutes. See the
:doc:`protocol API <../api/protocols>` for render settings and the
:doc:`Protocol Reference <../userguide/protocols>` for session records.

.. contents:: Protocols
   :local:
   :depth: 1

40 Hz Gamma Stimulation
-----------------------

``POST /api/v1/protocols/gamma/generate`` renders a carrier with a
sinusoidal 40 Hz amplitude envelope. The default carrier is 250 Hz
and the modulation depth is 0.8. With ``include_binaural`` enabled,
the left and right channels also carry tones 40 Hz apart. The linear
fade at each end lasts up to 30 seconds, capped at half the file length.

`Iaccarino et al. (2016) <https://pubmed.ncbi.nlm.nih.gov/27929004/>`_
studied mouse models and reported changes in amyloid after 40 Hz light
flicker. `Chan et al. (2022) <https://pubmed.ncbi.nlm.nih.gov/36454969/>`_
reported human feasibility and pilot studies of sensory stimulation.
Neither study tested this WAV generator.

Vagus Nerve Stimulation (tVNS-Inspired)
---------------------------------------

``POST /api/v1/protocols/vagus/generate`` produces sound. The name refers
to the inspiration for the presets. The renderer sends no electrical
stimulus and measures no nerve activity. The response cannot establish
vagal engagement. The preset names describe these signal patterns.

.. list-table::
   :header-rows: 1

   * - Mode
     - Rhythm
   * - ``ssp_inspired``
     - 0.1 Hz
   * - ``low_frequency``
     - 1 Hz
   * - ``anti_stress``
     - A sweep from 23.5 to 26.5 Hz and back over ten seconds
   * - ``anti_inflammatory``
     - 10 Hz, gated for one second in each two-second cycle

The carrier ranges from 100 to 600 Hz and defaults to 432 Hz. The
``delivery`` setting chooses amplitude modulation or a binaural frequency
difference. The default ``intensity`` is 0.7 on the digital amplitude scale.

HRV Coherence Training
----------------------

``POST /api/v1/protocols/hrv/generate`` renders a breathing guide.
The pitch rises from 300 to 400 Hz and falls back over a cycle.
At the default ``breathing_rate`` of six breaths per minute that cycle
lasts ten seconds (0.1 Hz). The request accepts 3 to 12 breaths per
minute. The renderer takes no heart rate input and keeps the requested
rate throughout the file.

`Lehrer and Gevirtz (2014) <https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2014.00756/full>`_
discuss resonance in heart rate variability (HRV) biofeedback.
An individual's resonance frequency can differ from the default.
The breath pacer below covers measurement with beat intervals.

Tinnitus Management
-------------------

``POST /api/v1/protocols/tinnitus/generate`` renders a noise signal.
The digital peak specifies a sample amplitude. It cannot tell you
the sound pressure at the ear or a person's tinnitus loudness.

.. list-table::
   :header-rows: 1

   * - Protocol
     - Signal
     - Digital peak
   * - ``notched_music``
     - Pink noise with a band removed around ``tinnitus_frequency``
     - 0.6
   * - ``residual_inhibition``
     - Pink noise for the first ten seconds of each 30-second cycle
     - 0.3
   * - ``masking``
     - Pink noise
     - 0.3

The default centre is 4,000 Hz. The default ``notch_width`` of 500 Hz
means 250 Hz on each side of the centre. The lower edge must stay
above zero. The response contains audio only. It records no change
in symptoms.

**Withdrawn: neuromodulation.** The native engine served brown noise under this
name, described as frequency-specific neuromodulation of auditory-cortex
plasticity, and the compatibility engine
(``/api/v3/clinical-protocols/tinnitus``) played tones at the matched tinnitus
pitch and at half of it under 8 Hz amplitude modulation. No cited protocol stood
behind either. Since 2026-11-25 both refuse the mode with 422 and its reason.
Sound aimed at or around the pitch (an acoustic coordinated-reset method, for
example) waits for an approved, cited protocol and a research boundary.

Autonomic Nervous System Targeting
----------------------------------

``GET /api/v1/protocols/ans/protocols`` lists the five preset modes,
including ``sympathetic``. The selector at
``POST /api/v1/protocols/ans/select`` requires ``rmssd_ms``, ``sdnn_ms``,
``lf_power``, ``hf_power`` and the account's explicit ``PUR-BIOMETRIC``
choice. The server returns a protocol description. A supplied ``goal``
does not override the measurements.

The selector divides LF power by HF power with a floor of 0.000001
on the denominator and uses the first matching rule.

.. list-table::
   :header-rows: 1

   * - Condition
     - Selected mode
   * - LF/HF above 2
     - ``stress_recovery``
   * - LF/HF above 1.5
     - ``parasympathetic``
   * - RMSSD below 20 ms
     - ``vagal_tone``
   * - Otherwise
     - ``balanced``

These thresholds implement the selection rule. Interpreting the
ratio as a direct measure of autonomic balance has important limitations,
as `Billman (2013) <https://pubmed.ncbi.nlm.nih.gov/23431279/>`_ explains.

Breath Pacer
-------------

Guided resonance breathing with real-time coherence feedback.

**Reference:** Lehrer et al., *Applied Psychophysiology and
Biofeedback*, 2000 — resonance frequency discovery sweeping
0.04–0.15 Hz to find individual optimal breathing rate.

**Breathing phases:** idle → inhale → (inhale_top_up) → hold_in → exhale →
hold_out → (repeat). A pattern lists only the phases it uses.

**Patterns and their sources.** Every pattern is served from one catalogue
(``src/fluctara/protocols/breath_patterns.py``), and each names the source of
its timing. A pattern whose timing no source supports is not served.

.. list-table::
   :header-rows: 1

   * - Pattern
     - Phases (seconds)
     - Source
     - What the source specifies
   * - ``coherence``
     - inhale 5, exhale 5
     - Lehrer & Gevirtz 2014, *Frontiers in Psychology* 5:756; Lin, Tai &
       Fan 2014, *Int. J. Psychophysiol.* 91(3):206–211
     - Resonance breathing near 0.1 Hz (6 per minute), inhale and exhale of
       equal length
   * - ``box``
     - inhale 4, hold 4, exhale 4, hold 4
     - Balban et al. 2023, *Cell Reports Medicine* 4(1):100895
     - Equal inhale, hold, exhale and hold for 5 min, e.g. 4 s each
   * - ``relaxation_478``
     - inhale 4, hold 7, exhale 8
     - Vierra, Boonla & Prasertsri 2022, *Physiological Reports*
       10(13):e15389
     - Inhale for a count of 4, hold 7 s, exhale for a count of 8
   * - ``physiological_sigh`` (cyclic sighing)
     - inhale 1.5, inhale again 1.5, exhale 6
     - Balban et al. 2023
     - A slow inhale, a second inhale that fills the lungs, then a slow,
       full exhale, self-paced for 5 min. The paper gives no seconds; these
       are the app's default pace, with the exhale the longest phase

The ``/api/v2/breath-pacer`` patterns keep their keys (``relaxation`` for
``relaxation_478``; ``inhale2`` for the second inhale) and add ``phases``,
``citation``, ``timing_source`` and ``source_protocol``. The ANS listing
``/api/v1/ans/breath-patterns`` and the guided-session scripts of
``/api/v5/ai-content`` take their patterns from the same catalogue. A script
pairs its intent with a pattern the way the breath pacer recommends (sleep with
4-7-8, stress relief with cyclic sighing, focus with box breathing, relaxation
with coherence); an intent with no cited pattern, such as energy, has no
breathing segment.

**Coherence thresholds:**

.. list-table::
   :header-rows: 1

   * - Level
     - Threshold
   * - Excellent
     - ≥ 0.85
   * - High
     - ≥ 0.70
   * - Medium
     - ≥ 0.50
   * - Low
     - ≥ 0.30

The default coherence breathing rate is 0.1 Hz (6 bpm), inside the
4.5–6.5 breaths per minute where most adults' resonance lies (Lehrer &
Gevirtz 2014). The resonance-frequency discovery mode sweeps the 0.04–0.15 Hz
range over a calibration session to find each user's individual
resonance frequency.

**API endpoint:** ``POST /api/v1/protocols/breath/start``

Chronotype Optimiser
---------------------

Adapts session timing based on the user's circadian type, using the
two-process model of sleep regulation.

**Reference:** Horne & Östberg, *International Journal of Chronobiology*,
1976 — Morningness–Eveningness Questionnaire (MEQ) scoring system.

**Two-process model:**

.. math::

   \text{Process S (sleep pressure):} \quad \tau = 18.2 \text{ hours}

.. math::

   \text{Process C (circadian):} \quad \tau \approx 24.2 \text{ hours}

**Chronotype classifications (MEQ):**

.. list-table::
   :header-rows: 1

   * - Type
     - MEQ range
   * - Definite morning
     - 70–86
   * - Moderate morning
     - 59–69
   * - Neither
     - 42–58
   * - Moderate evening
     - 31–41
   * - Definite evening
     - 16–30

The chronotype engine recommends optimal session windows and adjusts
carrier frequencies based on predicted alertness curves.

Individual Alpha Frequency (IAF)
--------------------------------

``POST /api/v1/protocols/iaf/estimate`` uses age and optional meditation
experience. It returns ``iaf_hz``, ``bands`` and a ``recommendation`` for the
requested cognitive state. This is a profile estimate.

``POST /api/v1/protocols/iaf/from-eeg`` analyses a supplied ``signal``
at its ``sample_rate`` and returns ``iaf_hz``, ``bands`` and ``confidence``.
The recording requires the explicit ``PUR-BIOMETRIC`` choice. The request
does not change an active scorer's target.

The detector separates a possible peak from the aperiodic background.
`Donoghue et al. (2020) <https://www.nature.com/articles/s41593-020-00744-x>`_
explain why those components matter. Fluctara uses its own estimator.

1. Average spectra of two-second Hann windows with 50% overlap.
   A shorter recording supplies a single periodogram.
2. Fit a line in log-log space over 2–6 Hz and 14–30 Hz to estimate
   the background. Search the 7–13 Hz band for the largest excess.
3. Require an interior peak at least 3 dB and three residual standard
   deviations above the background. Refine its frequency with a parabola
   through the peak and its neighbours.

For a detected peak, confidence is 0.5 plus the peak height in dB
divided by 20, capped at 0.95. When the detector cannot resolve a peak,
it returns the population default of 10 Hz with confidence 0.3.
Check both values before interpreting a frequency as a measurement.

Cross-Modal Protocol
---------------------

Combines auditory, visual, and haptic entrainment channels into a
unified protocol:

- **Auditory:** binaural/isochronic via headphones
- **Visual:** photic driving via LED goggles or screen flicker
- **Haptic:** vibrotactile pulsing via Apollo Neuro or similar wearable

Synchronisation across modalities uses a shared phase clock derived from
the SCPN L2 (neurochemical) layer.

**API endpoints:** ``/api/v1/crossmodal/*``
