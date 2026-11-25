# Clinical Protocols

Fluctara ships with clinically referenced entrainment protocols. Each protocol defines target frequencies, session duration, modulation parameters, and literature references. All protocol definitions live in `src/fluctara/protocols/generator.py`.

## 40 Hz Gamma Stimulation

**Reference:** Iaccarino et al., *Nature* 2016 — 40 Hz sensory stimulation reduces amyloid plaques and improves cognition in Alzheimer's mouse models. Subsequent human trials at MIT (Cognito Therapeutics) use daily 1-hour sessions of 40 Hz audio-visual entrainment.

|                  |                                        |
|------------------|----------------------------------------|
| Target frequency | 40 Hz (gamma band)                     |
| Carrier          | 250 Hz (default)                       |
| Modulation depth | 0.8                                    |
| Session duration | 60 minutes (MIT standard)              |
| Ramp time        | 30 seconds (raised cosine fade-in/out) |
| Modalities       | Binaural + isochronic (simultaneous)   |

The gamma protocol uses both binaural beats (left ear at carrier, right ear at carrier + 40 Hz) and isochronic amplitude modulation at 40 Hz with configurable duty cycle. The 30-second ramp prevents auditory startle artefacts.

**API endpoint:** `POST /api/v1/protocols/gamma/start`

## Vagus Nerve Stimulation (tVNS-Inspired)

These protocols target vagal afferent pathways through specific audio frequency and modulation parameters, and estimate autonomic state from HRV. Polyvagal Theory (Porges, 2011) is cited as the originating interpretive frame; note that the theory is scientifically debated, so the feature rests on the measurable HRV substrate rather than on the theory's specific neurophysiological claims.

|                  |                  |
|------------------|------------------|
| Base frequency   | 20 Hz            |
| Frequency range  | 250–1000 Hz      |
| Modulation rate  | 0.1 Hz           |
| Session duration | 30 minutes       |
| Intensity        | 0.7 (normalised) |

**Modes:**

1.  **SSP-inspired** — Safe and Sound Protocol–inspired listening therapy using frequency-modulated carriers that emphasise the speech prosody range (250–1000 Hz), targeting the ventral vagal complex.
2.  **Low frequency** — Sub-40 Hz modulation targeting the auricular branch of the vagus nerve.
3.  **Anti-stress** — Emphasis on parasympathetic activation via slow modulation (0.1 Hz) synchronised with resonance breathing.
4.  **Anti-inflammatory** — Targeting the cholinergic anti-inflammatory pathway through specific pulse-rate modulation.

**API endpoint:** `POST /api/v1/protocols/vagus/start`

## HRV Coherence Training

Heart rate variability coherence training targets the 0.1 Hz baroreflex resonance frequency, inducing maximal heart–brain synchronisation.

**Reference:** Lehrer & Gevirtz, *Applied Psychophysiology and Biofeedback*, 2014 — systematic review establishing 0.1 Hz (6 breaths per minute) as the optimal resonance frequency for HRV biofeedback training. The LF/HF ratio guides sympathetic/parasympathetic balance assessment.

|                     |                                                   |
|---------------------|---------------------------------------------------|
| Target frequency    | 0.1 Hz (baroreflex resonance)                     |
| Breathing rate      | 6 breaths/minute                                  |
| Session duration    | 20 minutes                                        |
| Adaptive difficulty | Available (adjusts pacing based on real-time HRV) |

The HRV protocol works in conjunction with the biometrics engine, consuming RR-interval data from a connected heart-rate sensor. The closed-loop controller adjusts audio pacing when the detected respiratory sinus arrhythmia drifts from the 0.1 Hz target.

**API endpoint:** `POST /api/v1/protocols/hrv/start`

## Tinnitus Management

Three tinnitus sounds, selectable per session. Parameters are personalised based on the patient's tinnitus frequency and loudness profile.

**Methods:**

| Method              | Principle                                                                                                               | Parameters                                                     |
|---------------------|-------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------|
| Notched music       | Remove energy at tinnitus frequency ± notch width from broadband audio, promoting lateral inhibition in auditory cortex | Default notch width: 500 Hz                                    |
| Residual inhibition | Post-stimulus suppression — deliver masking tone, then silence, measuring tinnitus reduction duration                   | Stimulus duration configurable                                 |
| Masking             | Amplitude-calibrated broadband masking above tinnitus loudness                                                          | Masking level: 0.3 (normalised above perceived tinnitus level) |

Default session duration: 30 minutes.

**Withdrawn: neuromodulation.** The native engine served brown noise under this name, described as frequency-specific neuromodulation of auditory-cortex plasticity, and the compatibility engine (`/api/v3/clinical-protocols/tinnitus`) played tones at the matched tinnitus pitch and at half of it under 8 Hz amplitude modulation. No cited protocol stood behind either. Since 2026-11-25 both refuse the mode with 422 and its reason. Sound aimed at or around the pitch (an acoustic coordinated-reset method, for example) waits for an approved, cited protocol and a research boundary.

**API endpoint:** `POST /api/v1/protocols/tinnitus/start`

## Autonomic Nervous System Targeting

Protocol for balancing sympathetic and parasympathetic tone, with selectable modes for specific clinical goals.

**Modes:**

| Mode            | Target                   | Mechanism                                         |
|-----------------|--------------------------|---------------------------------------------------|
| Parasympathetic | 0.1 Hz resonance (6 bpm) | Maximise vagal tone via respiratory coupling      |
| Sympathetic     | Elevated LF power        | Controlled sympathetic activation for performance |
| Balanced        | LF/HF ≈ 1.0              | Equilibrium between branches                      |
| Vagal tone      | High HF power            | Deep parasympathetic engagement                   |
| Stress recovery | Rapid HF recovery        | Post-stress parasympathetic rebound protocol      |

**API endpoint:** `POST /api/v1/protocols/ans/start`

## Breath Pacer

Guided resonance breathing with real-time coherence feedback.

**Reference:** Lehrer et al., *Applied Psychophysiology and Biofeedback*, 2000 — resonance frequency discovery sweeping 0.04–0.15 Hz to find individual optimal breathing rate.

**Breathing phases:** idle → inhale → (inhale_top_up) → hold_in → exhale → hold_out → (repeat). A pattern lists only the phases it uses.

**Patterns and their sources.** Every pattern is served from one catalogue (`src/fluctara/protocols/breath_patterns.py`), and each names the source of its timing. A pattern whose timing no source supports is not served.

| Pattern | Phases (seconds) | Source | What the source specifies |
|---------|------------------|--------|---------------------------|
| `coherence` | inhale 5, exhale 5 | Lehrer & Gevirtz 2014, *Frontiers in Psychology* 5:756; Lin, Tai & Fan 2014, *Int. J. Psychophysiol.* 91(3):206–211 | Resonance breathing near 0.1 Hz (6 per minute), inhale and exhale of equal length |
| `box` | inhale 4, hold 4, exhale 4, hold 4 | Balban et al. 2023, *Cell Reports Medicine* 4(1):100895 | Equal inhale, hold, exhale and hold for 5 min, e.g. 4 s each |
| `relaxation_478` | inhale 4, hold 7, exhale 8 | Vierra, Boonla & Prasertsri 2022, *Physiological Reports* 10(13):e15389 | Inhale for a count of 4, hold 7 s, exhale for a count of 8 |
| `physiological_sigh` (cyclic sighing) | inhale 1.5, inhale again 1.5, exhale 6 | Balban et al. 2023 | A slow inhale, a second inhale that fills the lungs, then a slow, full exhale, self-paced for 5 min. The paper gives no seconds; these are the app's default pace, with the exhale the longest phase |

The `/api/v2/breath-pacer` patterns keep their keys (`relaxation` for `relaxation_478`; `inhale2` for the second inhale) and add `phases`, `citation`, `timing_source` and `source_protocol`. The ANS listing `/api/v1/ans/breath-patterns` and the guided-session scripts of `/api/v5/ai-content` take their patterns from the same catalogue. A script pairs its intent with a pattern the way the breath pacer recommends (sleep with 4-7-8, stress relief with cyclic sighing, focus with box breathing, relaxation with coherence); an intent with no cited pattern, such as energy, has no breathing segment.

**Coherence thresholds:**

| Level     | Threshold |
|-----------|-----------|
| Excellent | ≥ 0.85    |
| High      | ≥ 0.70    |
| Medium    | ≥ 0.50    |
| Low       | ≥ 0.30    |

The default coherence breathing rate is 0.1 Hz (6 bpm), inside the 4.5–6.5 breaths per minute where most adults' resonance lies (Lehrer & Gevirtz 2014). The resonance-frequency discovery mode sweeps the 0.04–0.15 Hz range over a calibration session to find each user's individual resonance frequency.

**How coherence is measured.** Coherence is the share of the RR-interval power between 0.0033 and 0.4 Hz that lies within ±0.015 Hz of the strongest peak between 0.04 and 0.26 Hz. The power comes from a Lomb-Scargle periodogram of the RR tachogram sampled at the beats, on a 0.001 Hz grid. Breathing slowly and regularly at resonance concentrates the variability in one slow peak and scores high; beat-to-beat irregularity spreads it and scores low. It is scored over the last 64 s of beats received, and only once those beats span 25 s, the time the slowest searched rhythm (0.04 Hz) needs for one cycle. A score describes one RR series; it is not a physiological state and not evidence that a breathing protocol worked.

**API endpoint:** `POST /api/v1/protocols/breath/start`

## Chronotype Optimiser

Adapts session timing based on the user's circadian type, using the two-process model of sleep regulation.

**Reference:** Horne & Östberg, *International Journal of Chronobiology*, 1976 — Morningness–Eveningness Questionnaire (MEQ) scoring system.

**Two-process model:**

$$\text{Process S (sleep pressure):} \quad \tau = 18.2 \text{ hours}$$

$$\text{Process C (circadian):} \quad \tau \approx 24.2 \text{ hours}$$

**Chronotype classifications (MEQ):**

| Type             | MEQ range |
|------------------|-----------|
| Definite morning | 70–86     |
| Moderate morning | 59–69     |
| Neither          | 42–58     |
| Moderate evening | 31–41     |
| Definite evening | 16–30     |

The chronotype engine recommends optimal session windows and adjusts carrier frequencies based on predicted alertness curves.

## Individual Alpha Frequency (IAF)

The IAF protocol detects each user's peak alpha frequency (typically 8–13 Hz, with individual variation) via EEG spectral analysis. This personalised frequency replaces the generic 10 Hz default for alpha-targeting protocols.

Detection (`POST /api/v1/protocols/iaf/from-eeg`) separates the alpha peak from the aperiodic background, following Donoghue et al. (2020). The spectrum averages Hann-windowed 2-second segments that overlap by half (a shorter recording is one periodogram); a straight line fitted in log-log space over 2–6 Hz and 14–30 Hz models the 1/f background; the IAF is the 7–13 Hz bin that rises most above it, refined by a parabola through it and its neighbours. It counts as measured only if it is a peak inside the band, at least 3 dB and three residual standard deviations above the background. Otherwise the result is the population 10 Hz with source `default` and confidence 0.3. Confidence is 0.5 + height/20 dB, at most 0.95. Before 2026-11-19 the highest 7–13 Hz bin was taken as the IAF whatever lay under it, so pink noise read as alpha at 7.25 Hz with confidence 0.94; on simulated white, pink and brown noise the corrected detector reports alpha in about 1 % of 8-second recordings.

All frequency-dependent protocols can use IAF as the anchor:

- Alpha training targets IAF ± 0.5 Hz
- Theta-gamma cross-frequency coupling references IAF/2 (theta) and IAF × 4 (gamma)

**API endpoint:** `POST /api/v1/protocols/iaf/calibrate`

## Cross-Modal Protocol

Combines auditory, visual, and haptic entrainment channels into a unified protocol:

- **Auditory:** binaural/isochronic via headphones
- **Visual:** photic driving via LED goggles or screen flicker
- **Haptic:** vibrotactile pulsing via Apollo Neuro or similar wearable

Synchronisation across modalities uses a shared phase clock derived from the SCPN L2 (neurochemical) layer.

**API endpoints:** `/api/v1/crossmodal/*`
