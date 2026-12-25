<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Refund of a membership
-->

# Fixed (2026-12-25 — refund of a membership)

- **Membership.** A full refund of the running period ends a Polar membership
  at once. Polar returned the money and kept the subscription, and the server
  ignored the event. A partial refund, a refund of an earlier period and a
  refund of an upgrade keep access. The webhook endpoint at Polar has to
  receive `order.refunded` for this.
