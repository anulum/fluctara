<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Frames of the sockets
-->

# Fixed (2026-12-30 — frames of the sockets)

- A text that is no JSON, a binary frame or a list no longer ends a socket. The
  client receives an error frame, and what the socket holds for it stays: the
  seat in a group session, a running measurement, the subscription.
- The breath pacer names an unknown pattern, a wrong duration or a wrong test,
  and a group session a wrong visibility, room or name. Before, each of them
  ended the socket. A session of the pacer lasts at most 60 minutes, as over
  REST.
- A sample rate or a coherence input that no float can hold is refused by name.
