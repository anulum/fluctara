<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Limits of the EVS socket
-->

# Fixed (2026-12-31 — Limits of the EVS socket)

- `/ws/evs` checks every number of a frame and answers one outside its range with
  an error that names the field. It ended the connection, or took the number.
- The scoring window is 0.5–30 s, the interval 100–60 000 ms and the artefact
  threshold 1–10 000 µV, also for `EVSScorer` in Python. A frame carries at most
  65,536 voltages and a baseline 600 s of signal.
- The scoring runs in a thread, so other connections do not wait for it. The
  sockets count towards the 20 sensor sockets of an account.
