<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Native signal contracts
-->

# Native signal contracts

`fluctara-signal` owns ten signal-processing modules. Its runtime dependencies
are `fluctara-types`, `libm`, `num-complex`, `serde`, `serde_json` and
`thiserror`; Criterion is a development dependency. Public Rustdoc describes
every public field, variant and method and includes executable examples.
The crate enforces `deny(missing_docs)`.

Bare numeric slices do not carry sample units, clocks, calibration or missingness.
Callers supply finite values, valid sizes and a meaningful common time axis.
Some methods panic on structural errors; others return zero for insufficient
or degenerate input. A zero cannot always distinguish absence from unavailable
data. Features and threshold labels do not establish a diagnosis, consciousness,
causation, stimulus delivery or entrainment.

## FFT and density

`FFTProcessor::new(rate, N)` accepts a nonzero power of two and stores rate in Hz
without validation. Use a positive finite rate. Raw forward transforms use the
negative exponential sign and no normalisation; inverse transforms divide by
buffer length. Neither applies a window. Planned transforms require exactly N
complex samples: mismatch panics in debug; a short buffer may also panic in
release, while extra trailing values remain untransformed.

`power_spectrum` applies the symmetric Hann window to the first N samples and
returns N/2+1 bins at k*rate/N Hz with values `|FFT|²/N²`. Interior bins are not
doubled and window energy is not corrected. The values are input-unit squared,
not density. Short input panics; extra samples are ignored.

`welch_psd` averages complete Hann-windowed segments with scale
`1/(segment count * sum(Hann²) * rate)`. Interior bins are doubled except DC and
Nyquist. Values are input-unit squared per Hz. There is no mean subtraction or
detrending. The step truncates (1-overlap)*segment_len to an integer, at least
one; incomplete trailing samples are ignored. `sample_rate` must be finite and
positive, `segment_len` must be a power of two of at least four (so the
symmetric Hann window has nonzero energy) and at most the input length, and
`overlap` must be in `[0, 1)`; otherwise `welch_psd` panics (and the Python
binding `py_welch_psd` raises `ValueError`).

`hanning_window` returns empty for zero, [1] for one and [0,0] for two.
`fft::fft_in_place` rejects empty/non-radix-2 buffers, precomputes exact
root-of-unity twiddles to avoid iterative multiplication drift across large
transforms, and has no stored-rate or window dependency. `band_power` sums
zipped bin values in an inclusive Hz range, stopping at the shorter slice; it
does not multiply densities by bin width. `peak_frequency` uses the same pairing
and range and returns the last maximum on a tie, even for all-zero powers. None
means no eligible bin.

## Persistent filters

`BiquadFilter` uses the Audio EQ Cookbook response with coefficients divided by
a0 and transposed direct-form-II delay state. Rate and cutoff/centre are Hz;
Q is dimensionless. Positive finite rate/Q and 0<frequency<Nyquist are caller
preconditions, without checked errors. Low-pass/high-pass have unity DC/Nyquist
gain respectively; the band-pass has constant peak gain and notch rejects its
centre.

`process_sample` advances state. `process_buffer` mutates samples in order,
while `filter` allocates output of equal length. Both preserve delay state
between calls. Empty input is a no-op; `reset` clears state without redesigning.

`ButterworthBandpass` cascades a second-order high-pass and low-pass, each with
Q=1/√2. The upper edge is limited to 0.999*Nyquist; rate, lower edge and ordering
remain unchecked. The product response need not have exact −3 dB combined edges.

For two or more samples, `filtfilt` reflects
`min(max(15, min(ceil(2 * sample_rate / low_hz), 2048)), N − 1)` samples at each
end (covering two cycles of the low-frequency cutoff within the cap), resets
before each pass, reverses between passes and returns the centre slice.
It cancels steady-state phase while squaring amplitude response and suppressing
start/end transients when the recording spans the cutoff settling length. This
is cutoff-aware reflection padding with zero-state resets, not a full Gustafsson
initial-state solution or unbiased amplitude estimator.
Afterwards the state belongs to the reversed padded pass. Empty/one-sample input
uses the current forward state without reset; a following streaming filter call
must choose its own reset boundary.

## EEG targets and measured powers

`BrainwaveBand::from_frequency` classifies targets using strict upper bounds
4, 8, 13, 15, 30 Hz. Thus 13≤f<15 is SMR and target beta starts at 15. Negative
values classify Delta and NaN/+infinity Gamma; no admission validation occurs.
`freq_range` supplies nominal ranges, including overlapping SMR 12–15 Hz.

`BandPower` measures primary delta [0.5,4), theta [4,8), alpha [8,13), beta
[13,30) and gamma [30,100] Hz. SMR [12,15] overlaps alpha/beta and is excluded
from `total` and `dominant_band`. Bin values are summed without bin-width
integration and paired arrays stop at their shorter length. `relative` divides
all six fields by the five-band total; total<1e-15 returns an unchanged clone.
Assume finite nonnegative powers. Equal primary maxima select the last band,
so all-zero powers select Gamma.

Use `EEGProcessor::try_new` for external configuration. It checks for a
positive finite rate in Hz and a positive power-of-two window whose complex
buffer fits the addressable size. `EEGProcessor::new` panics on invalid
configuration. Both Python constructors report validation errors as `ValueError`.

`EEGProcessor` uses the first configured Hann FFT window, not Welch.
Spectral methods panic for a short signal. Artefact rejection is separate and
does not run automatically during spectral extraction. `peak_in_band` searches
both inclusive nominal endpoints, unlike half-open measured power bins.

Spectral entropy is Shannon entropy in bits over all FFT bin-power shares,
with zero/nonpositive total returning zero. It is not an anaesthesia-depth or
consciousness measurement. Spectral slope is log(power)-versus-log(Hz)
regression over inclusive 1–40 Hz, excluding powers≤1e-30. Fewer than three
usable bins or a near-singular regression returns the sentinel −1, which is
not an observed healthy baseline.

`permutation_entropy` clamps order to 2–8 and uses delay in samples; delay zero
is accepted. Too few samples returns zero. Strict swaps determine tied-value
ordering without random tie-breaking. Delay arithmetic must fit usize.
The result is ordinal-pattern entropy divided by ln(order!), not a seizure
classifier.

## Artefact heuristics

Amplitude checks interpret samples in microvolts. `has_artifact` compares the
whole input, not only the FFT window, with a fixed peak-to-peak threshold of
150 µV; empty input and equality return false. `has_artifact_above` accepts an
unchecked alternate threshold. A NaN or infinite sample makes either check true,
whatever the threshold, so a non-finite window never reaches the spectrum.

`classify_artifact` uses the whole input and a positive finite rate in Hz.
Movement takes priority when the largest adjacent-sample step is an outlier
among the window's own steps: its robust z-score (deviation from the median step
over 1.4826 × the median absolute deviation, `max_step_robust_z`) exceeds
`MOVEMENT_STEP_ROBUST_Z` = 8. The test has no units and ignores the rate, so a
clean rhythm of any amplitude or frequency is not a movement; until 2026-11-26 it
was a fixed 500 µV/s slope, which flagged any clean 10 Hz alpha of 8 µV or more. When more than half the steps are identical (rounding, `f32` input, ADC plateaus) the median absolute deviation is zero, and the spread falls back to √(π/2) × the mean absolute deviation. Steps within rounding of the window's magnitude (64 ε × max|x|) are not steps. A non-finite sample makes the window a movement.
Otherwise, input below 32 samples takes an amplitude-only branch:
peak-to-peak>150 µV yields Blink, otherwise Clean.

For any length ≥ 32 (including non-power-of-two epoch lengths), the signal is
Hann-windowed over its actual length and zero-padded to the next power of two
via `FFTProcessor::padded_power_spectrum`: Blink requires peak-to-peak>100 µV
and >60% power in inclusive 0.5–4 Hz; Muscle requires >50 µV and >40% in
inclusive 30–100 Hz.
Near-zero total returns Clean. Clean means no rule triggered, not sensor
qualification; thresholds have no clinical validation supplied here.

## HRV buffer and units

`HRVAnalyzer` retains accepted intervals in milliseconds, admitting only the
inclusive range 200–2500 and silently ignoring invalid/nonfinite values.
This numeric range is not normal-to-normal beat qualification.
At capacity the oldest interval is evicted. Use positive capacity, at least
ten for analysis; capacity zero is stored but panics on an accepted insertion.
`analyze` returns None below ten accepted intervals and does not clear state.

The `/api/v1/biometrics` service scopes this buffer to the account and
its current biometric decision. Changing the decision discards that service
window on the next access, even if the same account has already opted in again.
The low-level analyser has no access to the consent journal.

Mean HR is 60000/mean RR in bpm, not average instantaneous HR.
SDNN uses sample variance (N−1 denominator); RMSSD is the root mean square
successive difference, both in ms. pNN50 is a percentage, with strict >50 ms
differences.

LF/HF uses a 4 Hz held-value RR tachogram, mean-centred and Hann-windowed over
the recording, then zero-padded to the next power of two (at least 64).
One-sided bin power is `c_k * |X[k]|² / (sum(Hann²) * N_fft)` (`c_k = 2` for
interior bins, `1` for DC and Nyquist) so total spectral power conserves the
tachogram variance (`ms²`) independently of zero-padding. It is not linear
interpolation or Welch PSD. LF `[0.04, 0.15)` Hz (half-open) and HF
`[0.15, 0.40]` Hz are disjoint so a bin at `0.15 Hz` is counted once (in HF);
powers are ms² (since 2026-12-04, values are ~16/3 ≈ 5.33× higher than earlier uncompensated two-sided outputs, so pre-2026-12-04 values are ~5.3× lower; LF/HF is unaffected). LF/HF returns zero if HF≤1e-15.

RSA follows a separate linear 4 Hz resampling path, then mean removal,
forward/backward 0.15–0.40 Hz filtering and sample SD in ms. It returns zero
below 20 intervals or 32 uniform samples. No respiration signal is acquired
and this field is not a direct vagal-tone readout.

Sample entropy uses embedding 2 and tolerance 0.2*SDNN; no denominator
matches/nonpositive tolerance returns zero, while zero numerator with a
positive denominator yields +infinity. Its pair search is quadratic.
DFA uses power-of-two boxes from 4 through N/4, discards incomplete boxes
and clamps usable slopes to 0–2.5; fallback 1 covers insufficient data,
usable scales or a near-singular regression.

## HRV composite labels

Stress and recovery indices are uncalibrated 0–100 weighted composites.
Stress uses 50% RMSSD, 30% HR and 20% LF/HF after component clamping;
recovery uses 60% clamped RMSSD/100 and 40% pNN50.
`coherence_score` is `0.7*recovery+0.3*(100−stress)`, also 0–100,
rather than cross-signal coherence.

Ordered state rules are: DeepRelaxation for RMSSD>60, HR<60 and LF/HF<0.8;
Relaxed for RMSSD>40 and LF/HF<1.2; MildStress for 25<RMSSD≤40;
ModerateStress for 15<RMSSD≤25; HighStress for RMSSD≤15 or HR>100;
otherwise Balanced. Earlier matches win, including before the HR>100 rule.
Recovery and Unknown are public variants but this analyser does not emit them.
These labels describe thresholds and are not measured psychological states.

## Correlations and phase association

`coherence::pearson_correlation` uses the common prefix and clamps finite
nondegenerate results to −1..1; fewer than two pairs or denominator<1e-15
returns zero. `zscore_normalize` uses sample standard deviation, returning
false without mutation below two values or SD<1e-15. Nonfinite input is
not checked and can still return true.

`CoherenceAnalyzer::coherence_index` combines 70% absolute temporal Pearson
with 30% absolute Pearson of power bins after z-scoring, Hann windowing and
radix-2 zero-padding. Fewer than four pairs or failed normalisation returns
zero. It is not magnitude-squared cross-spectral coherence or a significance
test. `heart_brain_coherence` chooses the greatest absolute Pearson at
concurrent and positive 1–3 sample lags; fewer than ten pairs returns zero.
The caller supplies alignment and sample timing; lag association is not
causal direction.

`phase_locking_value` uses the common prefix of phases in radians and returns
the circular-mean magnitude. Empty input returns zero and constant offset
gives one; the mathematical range is 0–1 without an explicit rounding clamp.
It does not extract phases, establish clock alignment or prove stimulus
delivery/entrainment.

`correlation::pearson` instead asserts equal lengths and does not clamp.
The lag helpers return mean raw products x[i]*y[i+lag], without demeaning
or variance normalisation, in the product of input units. Positive lag pairs
earlier x with later y. Empty overlap returns zero.
`find_best_lag` maximises the signed score, retaining the earliest lag on a tie;
it does not maximise absolute Pearson. `cross_correlation_series` returns
ascending lags from −max_lag to +max_lag. Keep maximum lag, lengths and index
arithmetic within signed 32-bit range and bound allocation/work at the caller.

## Voice features

`detect_pitch` uses single-frame YIN (de Cheveigné & Kawahara 2002) with fixed
difference-window size, cumulative mean normalisation, first local dip below
0.15, a best-candidate fallback at≤0.5 and curvature-checked parabolic minimum
refinement (evaluating the fitted quadratic directly at the clamped offset
`delta ∈ [-0.5, 0.5]`, and returning the unrefined bin when curvature is flat
or concave). There is no pYIN/HMM smoothing. Rate and search bounds are Hz. It
returns None for inadequate frames, non-finite inputs, nonpositive/reversed
bounds or no accepted periodic candidate. Refined pitch is not clamped to bounds.

`jitter` divides mean adjacent absolute period differences by mean period;
`shimmer` applies the same ratio to positive cycle amplitudes. Consistent
positive units cancel. Below two values or mean<1e-15 returns zero. Ratios are
not clamped to 0–1.

`hnr` runs YIN once over 55–600 Hz and evaluates Boersma (1993) Hann
window-corrected normalised autocorrelation (`r_x(τ) = r_a(τ) / r_w(τ)`) over
80 ms frames (`20 ms` hop, mean-subtracted) around the estimated period with
parabolic peak refinement, reporting `10*log10(r/(1−r))` dB from the median
voiced peak (clamped to `[1e-6, 1 − 1e-6]`). Absent pitch, silence, or
non-positive correlation returns zero.

`analyze_voice` runs YIN once across 55–600 Hz (`VOICE_F0_MIN_HZ`..`VOICE_F0_MAX_HZ`)
and reuses the detected fundamental for both Boersma HNR and
fundamental-period-locked parabolic pulse tracking (local jitter and
DC-free dominant-excursion cycle peak shimmer after zero-phase 12 Hz sub-audio
baseline removal, pooled across all contiguous voiced stretches). `VoiceBiomarkers` carries optional pitch,
unclamped jitter/shimmer and HNR. There is no disease, identity or vocal-health
inference.

## EDF byte export

`EDFSignal` stores mutable metadata. `new` defaults to uV, physical range
−3200..3200 and full i16 digital range; transducer and prefilter are empty.
It stores the declared samples-per-record without validation.

`try_write_edf` is the sole EDF byte serialiser (the former infallible
`write_edf` path, which wrote silent `"0"` headers on formatting errors, has
been removed). It returns `Result<Vec<u8>, String>` containing a
`256 + 256 * channel_count` header followed by little-endian signed `i16`
samples (`records[record][channel][sample]`). Header duration is fixed at one
second. Reserved text is `EDF+C`, and no annotations channel is generated;
marking these bytes does not certify EDF+ interoperability.

Physical bounds are formatted by `format_edf_number` into 8-byte printable
ASCII (preferring exact fixed-point and falling back to compact scientific
notation when strictly more accurate) and verified against `is_edflib_number`,
which matches Teunis van Beelen's `EDFlib` 1.27 numeric header grammar
(`edflib_is_number`, supporting scientific `e`/`E` exponents since EDFlib
1.14). `try_write_edf` fails closed on empty signal lists, header width
overflows, non-finite or colliding 8-byte physical bounds,
`digital_min >= digital_max`, channel or `samples_per_record` mismatches, and
non-finite samples. Samples are calibrated against the exact header-formatted
physical endpoints, rounded, and clipped to `[digital_min, digital_max]`.
The function performs no file I/O or filtering.

## Experimental integrated information

`integrated_information_nats` takes `channels[variable][time]`, uses the shortest
common prefix and returns zero below two channels or channel-count+2 samples.
It estimates lag-one Gaussian predictive-information loss with a diagonal
ridge 1e-8*max(mean variance,1e-12). Factorisation/no-cut failures return zero.
Stationarity and Gaussian assumptions are not tested.

Through twelve channels it searches every bipartition; above twelve it tries
only singleton-versus-rest cuts. Selection minimises φ/min(part sizes);
the raw reported nats are the unnormalised φ at that cut, floored at zero.
`integrated_information` and `CoherenceAnalyzer::phi_approximation` map the
result through 1−exp(−φ). The mathematical range excludes one, but floating
point saturation can reach one. This is an estimator with explicit model
assumptions, not exact IIT or a validated consciousness/causality measure.

## Causal sensor frame projection

`SensorProjector` projects canonical `fluctara.frame.v1` `SignalFrame` streams
across 1.0–4000.0 Hz for open-string modalities (`EEG`, `ECG`, `PPG`, `RR`/`IBI`,
`respiration`, `fNIRS`, `EDA`/`GSR`, `EMG`, `pupillometry`, `IMU`, `temperature`
or custom hardware). All four `SamplePayload` encodings and both `SampleLayout`
orders are supported. Missing spans advance NCO/beat phase without injecting
corrupted mixer innovations; `QualitySeverity::Invalid` forces channel quality
to zero and `QualitySeverity::Warning` halves it.

Continuous waveforms use a `libm` causal complex baseband quadrature demodulator
coupled to a 2nd-order Type-II Costas PLL; inter-beat interval channels (`ms` or
`s` in 200–3000 ms) advance wrapped cardiac phase directly. Combined timing
uncertainty `sigma_tau_s` merges scientific-time `uncertainty_ns`, transport
jitter and missing-sample free-wheel duration. Channels with quality ≥ 0.05 and
`delta_phi_rad <= pi/6` route to `Tier1SubCyclePhaseLock` (admitting bound
`CompiledKuramotoV1` observation slots); channels with `delta_phi_rad > pi/6`
route to `Tier2MacroControl` (zeroing sub-cycle Kuramoto coupling while keeping
macro observables and accumulating pairwise `PLV` and `wPLI` shrinkage summaries).
`unplug_stream` removes active stream state and emits zero-quality Kuramoto slot
updates for glitch-free mid-session detachment.

## Python boundary and benchmarks

The signal binding exposes RustHRVAnalyzer, RustEEGProcessor, RustBiquadFilter,
RustCoherenceAnalyzer and RustSensorProjector (`WasmSensorProjector` in
`fluctara-wasm`; `ReferenceSensorProjector` in Python). Python's HRV dictionary
exposes time, frequency, composite, nonlinear (`sample_entropy`, `dfa_alpha`,
`rsa_ms`) and state fields.
The intelligence binding exposes voice, permutation entropy, PLV, heart-brain
association, artefact classification and Welch. It does not add general finite,
clock or clinical validation to these native slice functions.
The discovery Pearson/lagged APIs belong to fluctara-analytics rather than
being aliases of signal's raw-product lag helpers.

Criterion's signal_bench owns five workloads: persistent biquad processing of
44,100 samples, repeatedly mutated 1024-point complex FFT, Welch over 4096
constant samples at 256 Hz with 256-sample segments/50% overlap, permutation
entropy over 1024 constant samples at order 3/delay 1, and causal 4-channel
256 Hz 32-sample `SensorProjector` frame projection.
The biquad/projector states and mutable buffers are retained across iterations.
These workload contracts do not constitute physiological validation.

See the [Rust workspace](rust-crates.md), [feature reference](../theory/feature-reference.md) and [Python discovery bindings](../api/discovery.md).
