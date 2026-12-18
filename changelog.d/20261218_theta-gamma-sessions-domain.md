<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The theta-gamma session domain leaves the router
-->

# Changed (2026-12-18 — the theta-gamma session domain leaves the router)

- The theta-gamma session domain moved from `fluctara.api.v1.thetagamma` to the new
  package `fluctara.protocols.theta_gamma_sessions`. It covers the coupling modes,
  cognitive targets and phases, the parameter, protocol and session records, the six
  cited protocols, the IAF personaliser, the session manager and the coupling service.
- `fluctara.api.v1.thetagamma` keeps the process-wide service, the request models and
  the routes, and re-exports every name it defined. The routes, their OpenAPI operations
  and the session limits are unchanged, and the package imports nothing heavy.
