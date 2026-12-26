<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — BrainFlow stream lifecycle checks
-->

# Fixed (2026-12-26 — BrainFlow stream lifecycle checks)

- Check that a competing stream causes a native start error, the bench
  releases the session once and a retry records frames. Verify that stopping
  permits a restart and disconnecting stops the stream before release.
