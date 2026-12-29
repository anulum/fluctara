<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — WebSocket delivery
-->

# Fixed (2026-12-29 — WebSocket delivery)

- Keep the new group connection subscribed when an older tab for the
  same account closes on that worker. Other members no longer see a
  false departure.
- Keep a tab in its room when an older tab of the same account moves to
  another room at the same moment.
- Repeated or concurrent starts of one Redis backplane now share a
  single reader. One stop releases its subscriptions, including after
  recovery from an outage.
- Check room membership, private scores, feelings and synchrony on
  authenticated sockets across a real Redis relay.
