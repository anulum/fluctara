<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Stripe client
-->

# Changed (2026-12-30 — Stripe client)

- Move the Stripe client to 17.2.0 and its checkout call to the current
  interface. The extra `fluctara[billing]` installs the client. New checkouts
  through Stripe stay closed until this provider is qualified.
- Report a checkout that Stripe refuses as an unavailable provider.
