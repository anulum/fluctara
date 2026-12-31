<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Passkey answers
-->

# Security (2026-12-31 — passkey answers)

- Sign-up and sign-in with a passkey refuse CBOR that refers to its own parts,
  as the advisory GHSA-99m7-8jhv-5j97 of cbor2 advises for data from outside.
  cbor2 is raised to 6.4.0 and declared as a dependency. Update a server that
  can be reached from the internet now.
