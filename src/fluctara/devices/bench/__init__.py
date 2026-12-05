# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Harness
"""Hardware qualification harness for the implemented device adapters.

The harness turns a recorded session of one physical unit into a sealed bench
record: :mod:`fluctara.devices.bench.measure` holds the pure measurement
functions. A device path counts as qualified only through committed, verified
bench records; nothing in this package sets that state by hand.
"""
