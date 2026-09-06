# Space Weather & HRV Correlation

This page covers the space weather engine (Kp index, solar wind, Schumann resonance) and the HRV–geomagnetic correlation analysis module.

!!! note "Research Disclaimer"
    The correlation between geomagnetic activity and human HRV is based on early-stage research (McCraty et al. 2017, Gmitrov & Ohkubo 2002). Schumann resonance modulation by geomagnetic activity is real physics (Sátori et al. 2005), but session recommendations derived from these parameters are speculative and not clinically validated.

## Space Weather Engine

**Module:** `src/fluctara/spaceweather/simulator.py` **API Prefix:** `/api/v1/spaceweather`

The `SpaceWeatherSimulator` provides a cached snapshot of current geomagnetic conditions, including simulated Kp index, solar wind parameters, Schumann resonance estimation, cosmic ray flux, and session recommendations.

### Data Models

| Model                  | Fields                                                                                       | Description                                                                                                                |
|------------------------|----------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------|
| `KpIndex`              | `value`, `timestamp`                                                                         | Planetary K-index (0–9). Provides `storm_level` property: G1-Minor (≥5), G2-Moderate (≥6), G3-Strong (≥7), G4-Severe (≥8). |
| `SolarWind`            | `speed_km_s`, `density_cm3`, `temperature_k`, `timestamp`                                    | Solar wind parameters. Speed ~400 km/s nominal.                                                                            |
| `SchumannResonance`    | `primary_hz`, `amplitude`, `quality`, `timestamp`                                            | Schumann resonance fundamental (≈7.83 Hz). Amplitude and quality degrade with increasing geomagnetic activity.             |
| `SpaceWeatherSnapshot` | `kp`, `solar_wind`, `schumann`, `cosmic_ray_flux`, `geomagnetic_activity`, `recommendations` | Composite snapshot with all parameters and session recommendations.                                                        |

### Activity Classification

The engine classifies geomagnetic activity based on Kp:

- **quiet** — Kp \< 3
- **unsettled** — Kp 3–3.9
- **active** — Kp 4–4.9
- **storm** — Kp 5–6.9
- **severe_storm** — Kp ≥ 7

### Session Recommendations

The `recommendations` field in `SpaceWeatherSnapshot` includes:

| Field                     | Description                                                                                                                                                  |
|---------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `optimal_score`           | 0–1 composite score combining Schumann quality (50%), Kp factor (30%), and Schumann amplitude (20%).                                                         |
| `recommended_frequencies` | List of recommended entrainment frequencies. Always includes 7.83 Hz (Schumann fundamental). Adds 14.1 and 20.3 Hz harmonics during quiet periods (Kp \< 3). |
| `schumann_quality`        | 0–1 quality factor based on deviation from 7.83 Hz.                                                                                                          |
| `notes`                   | Human-readable session recommendations (e.g., "Geomagnetic storm — consider grounding protocols").                                                           |
| `confidence`              | 0–1 confidence score combining Schumann quality and Kp stability.                                                                                            |

## HRV–Geomagnetic Correlation

**Module:** `src/fluctara/spaceweather/hrv_correlation.py`

The `HRVGeomagCorrelator` discovers statistical relationships between a user's heart rate variability (HRV) metrics and concurrent geomagnetic conditions. This enables personalised session scheduling based on each user's individual sensitivity to space weather.

### Data Collection

The correlator accumulates two data streams:

**HRV samples** (per user):

| Field         | Type  | Description                                                                                  |
|---------------|-------|----------------------------------------------------------------------------------------------|
| `rmssd`       | float | Root mean square of successive RR-interval differences (ms). Primary parasympathetic marker. |
| `sdnn`        | float | Standard deviation of NN intervals (ms). Overall HRV indicator.                              |
| `lf_hf_ratio` | float | Low-frequency / high-frequency power ratio. Sympathovagal balance proxy.                     |
| `timestamp`   | float | Unix epoch timestamp of the measurement.                                                     |

**Geomagnetic samples** (global):

| Field             | Type  | Description                               |
|-------------------|-------|-------------------------------------------|
| `kp`              | float | Planetary K-index at measurement time.    |
| `schumann_hz`     | float | Schumann resonance fundamental frequency. |
| `cosmic_ray_flux` | float | Normalised cosmic ray flux (0–1).         |
| `timestamp`       | float | Unix epoch timestamp.                     |

### Correlation Analysis

Calling `analyze(user_id)` performs:

1.  **Temporal alignment** — each HRV sample is matched to the nearest geomagnetic sample within a 1-hour window. Samples without a match are discarded.
2.  **Pearson correlation** — five metric pairs are computed:
    - `rmssd_vs_kp` — parasympathetic tone vs. geomagnetic disturbance
    - `sdnn_vs_kp` — overall HRV vs. geomagnetic disturbance
    - `lf_hf_vs_kp` — sympathovagal balance vs. geomagnetic disturbance
    - `rmssd_vs_schumann` — parasympathetic tone vs. Schumann frequency
    - `sdnn_vs_cosmic_rays` — overall HRV vs. cosmic ray flux
3.  **Interpretation** — each correlation is classified by strength (`negligible` `|r|` \< 0.2, `weak` 0.2–0.4, `moderate` 0.4–0.7, `strong` ≥ 0.7) and direction (positive/negative).
4.  **Confidence** — based on sample count: `low` (\< 10), `moderate` (10–29), `high` (≥ 30).
5.  **Recommendations** — personalised session scheduling advice:
    - Negative RMSSD–Kp correlation → schedule during quiet periods (Kp \< 3)
    - Elevated mean Kp (≥ 5) → grounding protocols recommended
    - Low mean RMSSD (\< 20 ms) → alpha entrainment for parasympathetic support
    - Positive RMSSD–Schumann correlation → Schumann-locked protocols (7.83 Hz)

### Usage

``` python
from fluctara.spaceweather.hrv_correlation import (
    HRVGeomagCorrelator, HRVSample, GeomagSample,
)

correlator = HRVGeomagCorrelator()

# Collect samples over time
correlator.add_hrv("user_abc", HRVSample(rmssd=42.0, sdnn=55.0, lf_hf_ratio=1.3, timestamp=t))
correlator.add_geomag(GeomagSample(kp=2.5, schumann_hz=7.83, cosmic_ray_flux=0.75, timestamp=t))

# Analyse when sufficient data is available (≥3 aligned pairs)
report = correlator.analyze("user_abc")
if report:
    for corr in report.correlations:
        print(f"{corr.metric_pair}: r={corr.pearson_r:.3f} ({corr.interpretation})")
    for rec in report.recommendations:
        print(f"  → {rec}")
```

### HRVGeomagReport Fields

| Field             | Type        | Description                                         |
|-------------------|-------------|-----------------------------------------------------|
| `user_id`         | str         | User identifier                                     |
| `sample_count`    | int         | Number of aligned HRV–geomag pairs used in analysis |
| `correlations`    | list        | Five `CorrelationResult` objects (see above)        |
| `recommendations` | list\[str\] | Personalised session scheduling recommendations     |
| `mean_rmssd`      | float       | Mean RMSSD across the analysis window (ms)          |
| `mean_kp`         | float       | Mean Kp index across the analysis window            |
