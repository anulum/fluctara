# EVS — Entrainment Verification Score

The Entrainment Verification Score is a composite metric (0–100) computed from an EEG signal against a target frequency. It describes how much of the recorded spectrum sits at and around the target compared with a resting baseline. A score or a verified flag is not evidence that entrainment occurred or that a session had any effect.

Implementation lives in `fluctara-rs/crates/fluctara-evs/src/` (Rust) with a Python facade in `src/fluctara/evs/scorer.py`, which requires the compiled engine.

## Configuration

Default parameters (`EVSConfig`):

| Parameter               | Default | Meaning                                                                                   |
|-------------------------|---------|-------------------------------------------------------------------------------------------|
| `sample_rate`           | 256 Hz  | Declared input rate; not derived from timestamps                                          |
| `window_seconds`        | 5.0 s   | Requested window; the FFT window is this rounded **up** to a power of two (2048 samples, 8 s) |
| `update_interval_ms`    | 500 ms  | Minimum time between snapshots                                                            |
| `min_samples_for_score` | 3       | Rolling scores needed before confidence stops being discounted                           |
| `artifact_threshold_uv` | 150 µV  | A window whose peak-to-peak amplitude exceeds this is rejected; a heuristic, no source recorded |

The Python facade and the socket accept a window of 0.5–30 s, an interval of 100–60 000 ms and a threshold of 1–10 000 µV. The window may hold 131 072 samples and a baseline 600 s of signal.

## Spectrum and bands

Each window is Hann-windowed and transformed with one FFT; the power of a bin is `|X|² / n²`. No averaging across segments is applied (Welch's method exists in `fluctara-signal` as `welch_psd`, but the scorer does not use it).

Two band models answer different questions.

**Target classification** (`BrainwaveBand`): delta below 4 Hz, theta 4–8, alpha 8–13, SMR 13–15, beta 15–30, gamma from 30 Hz. The target band's range for the peak search is delta 0.5–4, theta 4–8, alpha 8–13, SMR 12–15, beta 15–30, gamma 30–100.

**Measured band power** (`BandPower`): five contiguous bands, half-open so that a bin on a shared edge belongs to the upper band only, plus the overlapping SMR sub-band.

| Band  | Range (Hz)   | In the five-band total |
|-------|--------------|------------------------|
| Delta | [0.5, 4)     | yes                    |
| Theta | [4, 8)       | yes                    |
| Alpha | [8, 13)      | yes                    |
| Beta  | [13, 30)     | yes                    |
| Gamma | [30, 100]    | yes                    |
| SMR   | [12, 15]     | no — overlaps alpha and beta |

An SMR target (13–15 Hz) is scored against the SMR sub-band. Until 2026-09-15 the table had no SMR entry and beta started at 15 Hz, so power between 13 and 15 Hz counted in no band and an SMR target could not score above 40.

## Baseline

The baseline is a resting recording collected before the session; its band powers are the reference P₀ for
`relative_increase`. They are put on the scale of a session window: a baseline at least one FFT window long
averages every full window it holds, stepping half a window, and a shorter one is Hann-windowed over its own
samples and zero-padded, so the same signal reads the same power either way. Finalising less than one second of
samples yields no baseline (`null`; `/baseline/stop` answers with an error) and keeps any earlier one. Until
2026-11-19 a short baseline was zero-padded before the window was applied, which read 9.5 % of a 640-sample
tone's power and inflated every later increase about tenfold, and a long one used only its first window.

## EVS snapshot

A snapshot appears only when the window is full, the update interval has elapsed, a target is set and the window is not rejected as an artefact.

| Field                  | Type   | Meaning                                                                                       |
|------------------------|--------|-----------------------------------------------------------------------------------------------|
| `target_hz`            | float  | Target frequency                                                                              |
| `target_band`          | string | `delta`, `theta`, `alpha`, `smr`, `beta` or `gamma`                                           |
| `target_band_power`    | float  | Summed spectrum power in the target band (µV² for input in µV)                                |
| `baseline_band_power`  | float  | The same quantity in the finalised baseline; 0 without one                                    |
| `relative_increase`    | float  | `max(0, (P − P₀) / P₀)` as a fraction; 0 without a baseline                                   |
| `spectral_peak_hz`     | float  | Frequency of maximum power within the target band's range                                   |
| `peak_alignment`       | float  | `max(0, 1 − abs(peak − target) / band width)`                                                    |
| `band_dominance`       | float  | Target band power divided by the five-band total                                              |
| `temporal_consistency` | float  | `1 − min(sd of recent scores / 30, 1)`; 0.5 before two scores exist                           |
| `evs_score`            | float  | Composite, 0–100                                                                              |
| `confidence`           | float  | `min(rolling scores / min_samples_for_score, 1) × signal_quality`                             |
| `is_verified`          | bool   | `evs_score ≥ 50` and `confidence ≥ 0.6`                                                       |
| `signal_quality`       | float  | Variance heuristic: 0.3 outside 1–10 000 µV², otherwise `1 − abs(log₁₀ var − 2.5) / 3` clamped to 0.5–1 |
| `band_powers_relative` | object | The five bands as fractions of their total, and `smr` as a fraction of the same total         |

## Composite score

$$\text{EVS} = 40 \cdot \min(\text{relative\_increase}, 1)

+ 30 \cdot \text{peak\_alignment}
+ 20 \cdot \min(\text{band\_dominance}, 1)
+ 10 \cdot \text{temporal\_consistency}$$

clamped to [0, 100]. Signal quality does not enter the score; it lowers `confidence` and therefore `is_verified`. Without a baseline the relative-increase term is zero and the score cannot exceed 60.

## Session summary and grade

`session_summary(duration_s)` reports the average and peak score, the average confidence, the snapshot, verified-snapshot and artefact counts, the caller-supplied duration, and `time_verified_pct`: verified snapshots as a percentage of all snapshots. Rejected windows produce no snapshot, so they are not in that denominator.

| Grade | `time_verified_pct` |
|-------|---------------------|
| **A** | ≥ 80                |
| **B** | ≥ 60                |
| **C** | ≥ 40                |
| **D** | ≥ 20                |
| **F** | < 20                |

With no snapshots the summary is all zeros and grade `F`. The summary and the snapshot count cover every snapshot of the session. `history(n)` returns only retained snapshots: at least the most recent 7,200 (one hour at the default interval), so a long session does not grow without bound. A window holding a NaN or infinite sample is rejected as an artefact.

## WebSocket streaming

`/ws/evs` accepts JSON messages with an `action`: `configure`, `baseline_start`, `baseline_data`, `baseline_finalize`, `start`, `samples`, `stop` and `reset`. Snapshots produced by `samples` are sent back as they occur.

## API endpoints

All under `/api/v1/evs`. Every signed-in account has its own scorer and session clock; the demonstration routes use a separate scorer per account.

| Method | Path                 | Purpose                                              |
|--------|----------------------|------------------------------------------------------|
| POST   | `/target`            | Set the target frequency                             |
| POST   | `/baseline/start`    | Begin baseline collection                            |
| POST   | `/baseline/sample`   | Add baseline samples                                 |
| POST   | `/baseline/finalize` | Finalise the baseline                                |
| POST   | `/baseline/stop`     | Alias of `/baseline/finalize`                        |
| POST   | `/session/start`     | Start a session                                      |
| POST   | `/session/stop`      | Stop the session and return its summary              |
| GET    | `/session/summary`   | Summary without stopping                             |
| POST   | `/sample`            | Score one sample                                     |
| POST   | `/samples`           | Score a batch; returns the last snapshot produced    |
| GET    | `/samples`           | Recent snapshots                                     |
| GET    | `/snapshot`          | Latest snapshot                                      |
| GET    | `/history`           | Snapshot history                                     |
| POST   | `/reset`             | Clear target, baseline and history                   |
| POST   | `/demo/start`        | Start a demonstration on a synthetic baseline        |
| POST   | `/demo/step`         | Score one synthetic second                           |
| POST   | `/demo/stop`         | Summary of the demonstration                         |

## Source files

| Component                  | Location                                        |
|----------------------------|-------------------------------------------------|
| EVS engine (Rust)          | `fluctara-rs/crates/fluctara-evs/src/`          |
| EVS facade (Python)        | `src/fluctara/evs/scorer.py`                    |
| EVS API routes             | `src/fluctara/api/v1/evs.py`                    |
| EVS WebSocket              | `src/fluctara/ws/evs.py`                        |
| EEG signal processing      | `fluctara-rs/crates/fluctara-signal/src/eeg.rs` |
