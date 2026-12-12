<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — lif documentation
-->

# Single-neuron simulation

The authenticated `/api/v1/lif` API runs an illustrative Leaky Integrate-and-Fire
model, identified by `model_version: fluctara.lif.v1`. Its outputs describe
synthetic threshold crossings. They contain no measured brain signal, device
response, individual effectiveness or recommended stimulus dose.

## Operations

| Operation | Controls | Result |
|---|---|---|
| `POST /simulate-entrainment` | Strict JSON described below. | `simulation`, `model_config`, model descriptions in the existing `recommendations` key, interpretation and timestamp. |
| `GET /frequency-response` | `min_freq` 0.1–50 Hz (default 1), `max_freq` 1–100 Hz (default 50), integer `steps` 5–50 (default 10). Minimum must not exceed maximum. | Inclusive ascending `frequency_response` and the first grid point with maximum simulated PLV. Equal endpoints are allowed. |
| `GET /brainwave-entrainment` | No input parameters. | Five fixed inputs: delta 2, theta 6, alpha 10, beta 20 and gamma 40 Hz. Existing `effectiveness_ranking` compares simulated PLV only; see `ranking_basis`. |

Each response includes `basis: synthetic_single_neuron_model`,
`physiological_measurement: false`, the model version and
`implementation: python-standard-library`. Comparisons use amplitude 0.5,
tau 20 ms, no noise, seed 0 and dt 0.1 ms; the sweep simulates one second per
point and the band comparison two seconds per band.

## Simulation body and refusal

| Field | Range | Default |
|---|---|---|
| `entrainment_freq_hz` | Finite number, 0.1–100 Hz. | Required. |
| `duration_s` | Finite number, 0.1–10 s. | 1.0 |
| `amplitude` | Finite number, 0–1 arbitrary model units/ms; zero is actual zero drive. | 0.5 |
| `tau_mem` | Finite number, 5–100 ms. | 20.0 |
| `noise_std` | Finite number, 0–0.5 model units per sqrt(ms). | 0.0 |
| `dt_ms` | Positive finite number, at most min(tau_mem, 100) ms; at most 100000 intervals. | 0.1 |
| `seed` | Integer, 0 through 2**64−1. | 0 |

Booleans, numeric strings, nonfinite values and undeclared JSON fields refuse
with HTTP 422. The application retains its sanitised framework validation
response. Numerical admission also returns an authored 422: an excessive step
budget gives `The simulation exceeds the 100000-step budget`; dt above tau
gives `The timestep must not exceed the membrane time constant`. A reversed
sweep returns `The maximum frequency must not be below the minimum`.
Admission precedes the simulation loop. No result is fabricated for bad input.

```json
{"entrainment_freq_hz":10.0,"duration_s":0.2,"amplitude":0.5,"noise_std":0.3,"seed":42,"dt_ms":0.1}
```

`simulation` retains firing rate, spike count, phase-locking value, heuristic
quality, mean membrane potential and drive frequency. It also reports `seed`,
the exact `seed_decimal` string,
`duration_s`, `dt_ms`, actual `steps`, model version, implementation and
`plv_status`. Phase locking is computed only over the whole drive cycles the
run spans, from the spikes within them: a run shorter than one cycle (a 0.1 Hz
drive over one second is a tenth of a cycle) yields PLV 0 and
`plv_status: insufficient_cycles`, because within part of a cycle every spike
shares nearly the same phase and any firing would read as locked. Fewer than two
spikes within the whole cycles yield PLV 0 and `plv_status: insufficient_spikes`;
this is absence of enough simulated events, not evidence about a person's
response. Frequency-grid points and the five band comparisons carry the same
`plv_status`. The request timestamp is not part of
the numerical replay guarantee.

## Compatibility and recovery

Route names, historical numeric response keys and the model imports from
`fluctara.api.v1.lif` remain. `fluctara.lif` owns the numerical implementation;
it needs only the Python standard library. There is no Rust LIF counterpart or
automatic native model selection. Existing shared native EEG phase metrics
are different calculations.

The explicit seed defaults to 0 and reset restores it. Equal requests replay
in the same Python/random implementation and version. Noise sequences across
Python versions are not promised to match. The complete final partial
interval, interval-end spike times and refractory remainder correct historical
numeric behaviour; old response values may therefore change. `recommendations`
now describes the model instead of prescribing increased amplitude or exposure.
See the [numerical contract](../theory/lif.md) for units and approximation.

The three numerical operations are stateless. Saved app settings use the
separate account-owned workspace contract below; no device command is issued.
For a source rollback restore the numerical module, routes, tests and docs
together. Reverting this implementation does not qualify earlier model claims.

## Account-owned workspace

`GET`, `PUT` and `DELETE /api/v1/lif/workspace` use the authenticated account;
the body cannot supply `user_id`. GET returns `preferences: null` when absent.
PUT accepts the complete document below and returns the committed preferences.
DELETE returns `deleted: true` or `false`, acting only on that account's row.

```json
{
  "schema_version": "fluctara.lif.workspace.v1",
  "simulation": {"entrainment_freq_hz":10.0,"duration_s":0.1,"amplitude":0.5,"tau_mem":20.0,"noise_std":0.3,"dt_ms":0.1,"seed":18446744073709551615},
  "min_freq": 2.0,
  "max_freq": 20.0,
  "steps": 5
}
```

The simulation and grid ranges above apply, including the actual model's
timestep and step-budget admission before saving. Strict finite fields,
unsupported versions and descending grids refuse with framework HTTP 422.
GET refuses corrupt, unsealable or unsupported stored controls with fixed
HTTP 503, `Saved model settings are unavailable`; explicit delete/save allow
owner recovery. Storage uses the existing SQL GenericStore and its configured
field-sealing policy. The existing privacy export and erasure include this row.
No new SQL table is introduced and no in-memory persistence success is used.

The numeric `seed` wire field retains its integer contract. Simulation and
model configuration include additive `seed_decimal`; workspace GET/PUT return
that exact string beside the preferences. JavaScript clients must use the
decimal string for replay and exports: parsing a large JSON integer as a
JavaScript Number loses digits. Encode admitted digit text as a raw JSON
integer for this API, rather than a numeric string or rounded Number.
Both comparison operations now declare their fixed controls in `model_info`,
including `seed_decimal: "0"`. They do not use the saved single-run settings.

The app's [single-neuron workspace](../userguide/neuron-model.md) exports
`fluctara.lif.export.v1` with decimal **string** seeds, actual per-result
control snapshots, model metadata, units and timestamps. This export's string
seed differs deliberately from the API request's numeric seed. Revert the
whole coordinated app/backend capability for source rollback; retain saved
data under the existing owner/privacy lifecycle rather than deleting it blindly.

## Python API

::: fluctara.lif
    options:
      members:
        - LIFSimulationRefused
        - LIFNeuronConfig
        - LIFSimulationResult
        - LIFNeuronEntrainment
