<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The protocols router is organised by protocol family
-->

# Changed (2026-12-18 — the protocols router is organised by protocol family)

- `fluctara.api.v1.protocols` is now a package with one module per protocol family:
  generated audio, protocol information, templates, individual alpha frequency,
  theta-gamma coupling, the autonomic nervous system, the breath pacer and generic
  sessions. The pieces they share are in `fluctara.api.v1.protocols.routing`. Each
  family registers on its own router under `/api/v1/protocols`, and the package's
  `router` includes them in the former order.
- Every route, request model, response and OpenAPI operation is unchanged, and so are
  the four queued audio generators and the template audio render. The package
  re-exports every name the former module defined.
