<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Serial device selection
-->

# Fixed (2026-12-25 — Serial ports for local sensors)

- Check the port before opening a FreeEEG, IronBCI, OpenBCI, Shimmer3
  or BLED112 device. A blank port now returns a request error.
- Reject a Bluetooth address when the serial driver would ignore it.
  Ganglion and BrainBit dongles still accept an optional address.
  Playing a recording requires no port.
