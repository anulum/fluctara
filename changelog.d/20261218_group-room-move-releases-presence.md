<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — A group session socket that moves to another room leaves the previous one
-->

# Fixed (2026-12-18 — a group session socket that moves to another room leaves the previous one)

- A `/ws/group` socket that created or joined another room stayed registered in the room it came from:
  - it kept receiving that room's presence frames;
  - it kept the room's backplane channel open;
  - it lingered there after disconnecting.
- Moving now releases the previous room exactly as a disconnect does: the seat stays, and the others hear `participant_left`.
  - A refused create or join leaves the socket where it was.
  - Joining the same room releases nothing.
  - A membership the room had already dropped is cleared without a second announcement.
  - Another socket of the same account keeps its own presence.
