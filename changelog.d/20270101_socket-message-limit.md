<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Largest message of a socket
-->

# Changed (2027-01-01 — Largest message of a socket)

- The server closes a WebSocket connection with code 1009 on a message of more
  than 8 MiB instead of reading up to 16 MiB. `/ws/cymatics` promises 8 MiB for a
  recorded signal; the commands of the other sockets end at 2 MiB. A host that runs
  the service already adds `--ws-max-size 8388608` to the start command in its
  unit before the next release.
