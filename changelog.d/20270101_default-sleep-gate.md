<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Default sleep gate of the native engine
-->

# Fixed (2027-01-01 — Default sleep gate of the native engine)

- The closed-loop engine plays slow-wave sleep cues only behind a sleep gate. A
  host that configures none gets the default: 60 s of sustained N2/N3 activity
  before the first cue and a 30 s pause at each sign of waking. Until now such
  a host got cues from the first slow wave. The web app has attached the gate
  itself since 0.5.3; this covers native hosts and direct users of the engine.
- A pause of more than 2 s in the EEG, also while another sensor goes on,
  unplugging the sensor or clearing a stop of the engine begins the 60 s entry
  again. A gate that was open before the interruption used to stay open.
