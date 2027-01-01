<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2027 Miroslav Šotek. All rights reserved.
© Code 2020–2027 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Code contrast and page widths in the manuals
-->

# Fixed (2027-01-01 — reading the manuals on narrow screens)

- Long paths and settings in the Sphinx reference wrap inside the page.
  Code blocks keep their line breaks. Inline formulas in the manual
  keep their screen reader text without widening the page.
- Readers can use the arrow keys to scroll wide tables in either manual
  and the browser compatibility table on the sensory map. On phones,
  that table keeps the browser names above their columns.
- Code examples use stronger contrast in both manuals. The browser now
  checks accessibility on small and large screens and reports pages
  that scroll sideways at 320, 390 or 1280 CSS pixels.
