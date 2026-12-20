<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — CI requirements layout
-->

# Changed (2026-12-20 — CI dependency files)

- Moved CI dependency inputs and hash-locked requirements into
  `requirements/ci/`. For example, install the Python 3.14 environment with
  `python -m pip install --require-hashes -r requirements/ci/requirements-ci-py3.14.txt`.
  Package versions and hashes are unchanged.
