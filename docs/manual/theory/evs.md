# EVS — Entrainment Verification Score

The Entrainment Verification Score is a real-time composite metric (0–100) that quantifies how effectively audio stimulation drives neural oscillation toward a target frequency. It is the primary outcome measure for every Fluctara session.

Implementation lives in `fluctara-rs/crates/fluctara-evs/src/` (Rust) with a Python API facade in `src/fluctara/evs/scorer.py`.

## Configuration

Default EVS pipeline parameters (`EVSConfig`):

| Parameter            | Default | Description                                    |
|----------------------|---------|------------------------------------------------|
| `sample_rate`        | 256 Hz  | EEG input sample rate                          |
| `window_size`        | 5.0 s   | Sliding analysis window duration               |
| `fft_window`         | 2048    | FFT length (next power of 2)                   |
| `update_interval`    | 500 ms  | Snapshot emission interval                     |
| `artifact_threshold` | 150 µV  | Peak-to-peak rejection threshold (Welch, 1967) |

## EVS Snapshot

Each snapshot emitted by the EVS engine contains:

| Field                  | Type   | Description                                                     |
|------------------------|--------|-----------------------------------------------------------------|
| `target_hz`            | float  | The stimulus frequency the session is targeting                 |
| `target_band`          | string | Brainwave band name (delta/theta/alpha/beta/gamma)              |
| `target_band_power`    | float  | Absolute power in the target band (µV²/Hz)                      |
| `baseline_band_power`  | float  | Baseline power recorded during calibration                      |
| `relative_increase`    | float  | Percentage increase from baseline: $(P - P_0) / P_0 \times 100$ |
| `spectral_peak_hz`     | float  | Actual peak frequency in the analysis window                    |
| `peak_alignment`       | float  | How closely the spectral peak aligns with target (0–1)          |
| `band_dominance`       | float  | Target band's share of total spectral power (0–1)               |
| `temporal_consistency` | float  | Stability of target power across successive windows (0–1)       |
| `evs_score`            | float  | **Composite score** (0–100)                                     |
| `confidence`           | float  | Confidence level in the measurement (0–1)                       |
| `is_verified`          | bool   | Whether the session passes the verification threshold           |
| `signal_quality`       | float  | EEG signal quality metric (0–1)                                 |
| `band_powers_relative` | object | Relative power in all five canonical bands                      |

## Composite Score Calculation

The EVS score combines five sub-metrics into a weighted composite:

$$\text{EVS} = w_1 \cdot \text{relative\_increase}
  + w_2 \cdot \text{peak\_alignment}
  + w_3 \cdot \text{band\_dominance}
  + w_4 \cdot \text{temporal\_consistency}
  + w_5 \cdot \text{signal\_quality}$$

The score is scaled to \[0, 100\] and gated by signal quality — if `signal_quality` falls below a threshold (typically 0.3), the snapshot is marked low-confidence and excluded from session grading.

## Brainwave Bands

Band power is computed via Welch's method with Hann windowing. The canonical band boundaries (`fluctara-signal::eeg.rs`):

| Band                      | Range (Hz) |
|---------------------------|------------|
| Delta                     | 0.5 – 4    |
| Theta                     | 4 – 8      |
| Alpha                     | 8 – 13     |
| SMR (sensorimotor rhythm) | 12 – 15    |
| Beta                      | 15 – 30    |
| Gamma                     | 30 – 100   |

## Session Grading

At session end, the EVS engine computes a letter grade from the percentage of time the session was verified (`is_verified == true`):

| Grade | Verified time |
|-------|---------------|
| **A** | ≥ 80%         |
| **B** | 60 – 79%      |
| **C** | 40 – 59%      |
| **D** | 20 – 39%      |
| **F** | \< 20%        |

## WebSocket Streaming

For real-time applications, EVS snapshots stream over WebSocket at `/ws/evs`. Each message is a JSON-serialised `EVSSnapshot`. The client sends EEG samples; the server responds with scored snapshots at the configured update interval.

## API Endpoints

| Method | Path                          | Description                                   |
|--------|-------------------------------|-----------------------------------------------|
| POST   | `/api/v1/evs/start`           | Start an EVS scoring session                  |
| POST   | `/api/v1/evs/stop`            | Stop the active EVS session                   |
| GET    | `/api/v1/evs/snapshot`        | Retrieve the latest EVS snapshot              |
| GET    | `/api/v1/evs/history`         | Retrieve snapshot history for current session |
| GET    | `/api/v1/evs/baseline`        | Get or set baseline calibration data          |
| POST   | `/api/v1/evs/calibrate`       | Run baseline calibration                      |
| GET    | `/api/v1/evs/config`          | Retrieve active EVS configuration             |
| PUT    | `/api/v1/evs/config`          | Update EVS configuration                      |
| GET    | `/api/v1/evs/session-summary` | Get session summary with grade                |
| GET    | `/api/v1/evs/bands`           | Get canonical brainwave band definitions      |
| POST   | `/api/v1/evs/analyze`         | Run offline EVS analysis on stored EEG data   |

## Source Files

| Component                  | Location                                        |
|----------------------------|-------------------------------------------------|
| EVS engine (Rust)          | `fluctara-rs/crates/fluctara-evs/src/`          |
| EVS engine (Python facade) | `src/fluctara/evs/scorer.py`                    |
| EVS ORM engine             | `src/fluctara/evs/orm_engine.py`                |
| EVS API routes             | `src/fluctara/api/v1/evs.py`                    |
| EVS WebSocket              | `src/fluctara/ws/evs.py`                        |
| EEG signal processing      | `fluctara-rs/crates/fluctara-signal/src/eeg.rs` |
