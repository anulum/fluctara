<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Passkey settings of a new installation
-->

# Fixed (2026-12-22 — Passkey settings of a new installation)

- `deploy/setup.sh` writes the passkey domain and origin that production
  requires. The server of a new installation refused to start without them.
  Existing environment files stay as they are.
