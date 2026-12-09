<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Optical fNIRS and HD-DOT API Reference
-->

# Optical fNIRS and HD-DOT

**Modules:** `src/fluctara/devices/optical/`, `src/fluctara/research/bids_nirs.py`, `src/fluctara/research/bids_nirs_validation.py`, `src/fluctara/api/v1/optical.py`
**Prefix:** `/api/v1/optical`

Fluctara provides non-invasive optical continuous-wave and time-domain functional near-infrared spectroscopy (CW/TD-fNIRS) and high-density diffuse optical tomography (HD-DOT) processing, SNIRF v1.1 HDF5 serialisation, Lab Streaming Layer (LSL) local-runtime intake, and BIDS-NIRS v1.9.0 dataset export.

Every hardware profile is classified as `ADAPTER_IMPLEMENTED_UNQUALIFIED` until verified on real bench hardware. Local LSL hardware transports are refused on hosted production servers (`LocalHardwareRuntimeRequiredError`). For time-domain devices (such as Kernel Flow2), the MBLL pipeline operates on integrated continuous-wave intensity streams (`ΔOD = −log10(I / I0)`), not time-of-flight moment reconstruction.

`h5py` is an optional dependency imported lazily on SNIRF I/O so server startup, profile lookup, and MBLL processing succeed when `h5py` is absent; `/api/v1/optical/bids-nirs-export` returns HTTP `503` (releasing the reserved export unit) when `h5py` is not installed.

## Endpoints

| Method | Path | Access | Description |
|---|---|---|---|
| `GET` | `/api/v1/optical/profiles` | Authenticated reference | List the six non-invasive optical fNIRS / HD-DOT LSL profiles (`Artinis`, `NIRx`, `Cortivision`, `Gowerlabs`, `Kernel`, `Optohive`), wavelengths, nominal sampling rates, short-separation capability, and unqualified status. |
| `POST` | `/api/v1/optical/mbll` | Authenticated + `PUR-BIOMETRIC` | Compute Modified Beer–Lambert Law `Δ[HbO2]`, `Δ[HbR]`, and `Δ[HbT]` (`µmol/L`) using Prahl (1999) exact 2 nm base-10 molar extinction coefficients (`650–950 nm`) and Scholkmann & Wolf (2013) age/wavelength Differential Pathlength Factors, with optional OLS short-separation (`<= 15 mm`) superficial scalp regression. |
| `POST` | `/api/v1/optical/bids-nirs-export` | Authenticated + `PUR-BIOMETRIC` + 1 export unit | Stage, validate fail closed, and stream a deterministic BIDS-NIRS v1.9.0 ZIP archive containing SNIRF v1.1 HDF5 recordings (requiring all six SNIRF v1.1 `/nirs/metaDataTags`: `SubjectID`, `MeasurementDate`, `MeasurementTime`, `LengthUnit`, `TimeUnit`, `FrequencyUnit`), probe-scoped `*_optodes.tsv` / `*_coordsystem.json` (`sub`/`ses`/`acq` only, without `task-` or `run-`), run-scoped `*_nirs.json` / `*_channels.tsv` / `*_events.tsv`, and HMAC-SHA256 subject pseudonyms with zero server residue. Returns HTTP `503` when `h5py` is absent. |

## Modules

| Module | Responsibility |
|---|---|
| `src/fluctara/devices/optical/prahl_hemoglobin_1999.py` | Exact 151-row 2 nm (`650–950 nm`) Prahl (1999) OMLC haemoglobin base-10 molar extinction tabulation |
| `src/fluctara/devices/optical/mbll.py` | Linear extinction interpolation between Prahl rows, Scholkmann & Wolf (2013) DPF, deterministic MBLL inversion, and OLS short-separation regression |
| `src/fluctara/devices/optical/snirf_reader.py` | Lazy-`h5py` SNIRF v1.1 HDF5 writer, fail-closed reader enforcing all six mandatory `metaDataTags` and case-sensitive units, and metadata tag extractor |
| `src/fluctara/devices/optical/fnirs_lsl.py` | Optical fNIRS / HD-DOT device profiles, production-profile refusal, real `pylsl` clock-corrected chunk capture, and CW MBLL bridge |
| `src/fluctara/research/bids_nirs.py` | Standalone BIDS-NIRS v1.9.0 exporter enforcing probe-scoped optode/coordsystem entity rules and SNIRF-to-BIDS unit consistency |
| `src/fluctara/research/bids_nirs_validation.py` | Fail-closed BIDS-NIRS v1.9.0 schema, entity-order, SNIRF v1.1, and text + HDF5 personal-data validator |
| `src/fluctara/api/v1/optical.py` | Authenticated HTTP surface with `PUR-BIOMETRIC` privacy-choice checks, durable export-unit accounting, caller-safe 400 refusals, and HTTP 503 missing-`h5py` refusal |
