<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — The wearables compatibility surface keeps its pre-split public names
-->

# Fixed (2026-12-18 — the wearables compatibility surface keeps its pre-split public names)

- The split of the wearables compatibility service into one bridge per provider (`d1f77ef4..cb5e1394`) removed 158 public Python names. CI run 50307851213 on `cb5e1394` failed its public API comparison for that reason. They are importable again:
  - `fluctara.devices.wearables_compat` again exports the Terra constants, the two webhook errors, `reset_terra_replay_cache` and the six records.
  - Its `WearablesCompatibilityService` again has all 67 provider methods by their old names. Each delegates unchanged to its bridge.
  - `fluctara.api.v1.wearablescompat` again exports every route function and request model.
- New code calls the bridges (`service.apple_watch.status()`) and imports from the provider modules.
