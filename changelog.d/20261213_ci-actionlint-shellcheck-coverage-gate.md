<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — ShellCheck in workflow linting and Python full-coverage check
-->

# Changed (2026-12-13 — ShellCheck in workflow linting and Python full-coverage check)

- Extracted the 160 graduated 100.00% module coverage checks from `.github/workflows/ci-coverage-evidence.yml` into `tools/verify_full_coverage_modules.py`, loading the combined `.coverage` database once and reporting every failing or unmatched group in one pass.
- Re-enabled ShellCheck inside Actionlint in `.github/workflows/ci-static-analysis.yml` and `tools/preflight.py` now that the large inline coverage shell block is no longer embedded in YAML.
- Added `tools/verify_full_coverage_modules.py` to the workflow-governance 100.00% coverage gate in `.github/workflows/ci-static-analysis.yml` and recorded the command parity entries in `tools/ci_command_parity.json`.
