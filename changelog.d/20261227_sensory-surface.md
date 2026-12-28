<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Sensor placement in the 3D view
-->

# Fixed (2026-12-27 — Sensor placement in the 3D view)

- Replacing or rejecting a calibration file lets the viewer release
  unused coordinates while the reference skin stays open. The site and
  the Devices view now share the same calculations for sensor placement
  and depth.
- Opening two structures in the same reference now shares the work
  of loading their meshes. A late result cannot restore a closed view.
