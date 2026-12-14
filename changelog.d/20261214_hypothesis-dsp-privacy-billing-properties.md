<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Hypothesis property qualification for DSP, privacy and billing
-->

# Added (2026-12-14 — Hypothesis property qualification for DSP, privacy and billing)

- Added deterministic Hypothesis property suites in `tools/qualification/test_dsp_invariants_properties.py`, `tools/qualification/test_privacy_invariants_properties.py` and `tools/qualification/test_billing_invariants_properties.py` covering compiled DSP bounds and spectral/eigendecomposition invariants, minimised consent-proof isolation and retention expiry, offline Ed25519 listening leases, durable grant authority transitions and Standard Webhooks Polar signature verification.
- Wired all three property suites into `.github/workflows/defensive-testing.yml` under `mypy --strict` and `pytest --hypothesis-show-statistics`.
