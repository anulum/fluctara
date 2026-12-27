# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — How the optional device packages are installed
"""Name the command that installs the optional device packages."""

#: Fluctara is on no package index, so the command names the source folder and not the package:
#: whoever registers a free name decides what ``pip install`` brings to the computer.
INSTALL_DEVICE_PACKAGES = (
    "Install the device packages in the source folder with: pip install -e '.[devices]'"
)
