<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Output generators return owned double buffers
-->

# Changed (2026-12-14 — output generators return owned double buffers)

- `RustNoiseGenerator.generate`, `RustBinauralGenerator.generate`,
  `RustIsochronicGenerator.generate` and `RustGenerativeEngine.generate` of the
  compiled engine return an owned `array('d')` per channel instead of a Python
  list (a pair of arrays for the binaural generator). The samples are the same
  values. Code that needs a list calls `list(channel)`.
- Measured on one workstation core of a shared host: a call takes 20 to 72 %
  less processor time across 65,536 to 4,194,304 frames; at two million samples
  other Python threads pause for 11 to 13 ms (27 to 64 ms with the lists).
