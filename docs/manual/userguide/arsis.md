<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Editorial listening workspace guide
-->

# ARSIS editorial listening

Open **Listen → ARSIS suggestions** (`/arsis`) and sign in. The interface follows your English or Slovak preference. Choose an editorial goal, or leave the goal automatic to use the server's UTC scheduling policy. Optional context starts blank; only values you supply are sent. RMSSD/SDNN use milliseconds, heart rate uses BPM, and the other context inputs use 0–100. A supplied zero remains zero.

## Suggestions and preferences

Suggestions show the declared catalogue frequency and duration, an editorial rank, and the server's supplied reasons. Rank is not a probability of benefit; readiness and expected clinical effectiveness are unknown. You can also inspect and explicitly select a catalogue entry without requesting recommendations.

Choose preferred goals in order, move them earlier, or remove them. Save preferences explicitly, then reload to restore the committed account data. The six UTC schedule buckets can use a selected goal or automatic fallback. Unknown saved scheduling data stay retained until you explicitly change a supported bucket. Advanced scalar settings are generic stored preferences; they do not change playback volume or establish a physiological measurement. Existing scalar and scheduling maps merge on the server, so the editor does not pretend to delete those keys.

## Deliberate raw tone playback

After selecting a catalogue entry, choose binaural or isochronic interpretation and a duration from 1 to 60 minutes. Press Play yourself. The existing listening admission policy checks your account and duration; a menu link or saved preference grants no additional access. Binaural output uses separate stereo tones on a 200 Hz carrier with the declared frequency difference. Isochronic output pulses a 200 Hz carrier at the declared frequency. Begin at a low volume.

This is an explicitly labelled raw tone interpretation. The catalogue's internal preset identifier does not prove that this interpretation is the internal preset, an ambient programme or delivered brain entrainment. Pause/resume, Stop, position, volume and stereo balance use the existing procedural audio player. Pause and seek do not count as new starts. Tone type and duration stay frozen during admission and playback. A refused or uncertain admission retains the exact intent for a retry; Stop releases owned pending resources. Leaving the page or changing account disposes playback.

## Your reports and statistics

Playback creates no automatic completion report. Separately report duration and completion if you choose, then explicitly submit the report. It is labelled session metadata. A subjective rating starts unselected; choosing 0 is valid and differs from no rating. Statistics display user ratings, supplied session EVS and legacy unknown scores separately. An empty source has no mean. These records establish no clinical measurement, diagnosis or treatment effect.

A lost write acknowledgement may mean that the append already committed. The workspace does not automatically repeat it: reload actual saved data, review the result and explicitly acknowledge before another write. If only the statistics refresh fails after an acknowledged report, the confirmed report remains confirmed. A disconnected service is shown as unavailable, never as fabricated defaults or a saved result.
