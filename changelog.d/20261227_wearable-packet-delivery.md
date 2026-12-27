<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Wearable subscriptions
-->

# Fixed (2026-12-27 — Wearable subscriptions)

- Stopping a Bluetooth heart rate stream inside a callback no longer
  raises an error on the next beat. A new subscriber receives only
  new packets, even when it uses the same callback. This also keeps
  an Apple Watch sample with the subscription that received it.
