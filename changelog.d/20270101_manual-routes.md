<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Manual routes and scoring examples
-->

# Fixed (2027-01-01 — routes in the manuals)

- The configuration guides show how to set up the EVS scorer on an
  authenticated WebSocket. The first session uses a synthetic signal
  and explains which scorer holds a baseline and a session summary.
- Both manuals distinguish protocol session records from WAV generation
  and show how to retrieve one recorded outcome as a FHIR Observation.
  The examples use the signed-in account for history, goals, notifications
  and saved content.
- Integration tests compare the HTTP and WebSocket operations named in
  the two manuals with the mounted application and send the printed
  scoring messages through the EVS socket.
