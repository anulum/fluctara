<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — ShellCheck for every tracked shell script
-->

# Added (2026-12-17 — ShellCheck for every tracked shell script)

- The configuration lint job now runs ShellCheck 0.11.0 over every tracked shell script.
  - It covers the deployment, development-container, operations and tool scripts: 19 today.
  - Before, ShellCheck only checked workflow run blocks.
  - The release comes from the hash-locked lint set (shellcheck-py 0.11.0.1). The step refuses an older copy on the runner.
- A frozen pre-commit hook runs the same release on staged scripts.
- All 19 scripts already pass the default rules, so no script changed.
