# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Terminology

from __future__ import annotations

import fluctara.clinical
import fluctara.clinical.terminology
from fluctara.clinical.terminology import (
    condition_profile,
    map_icd10,
    map_loinc,
)


def test_map_loinc_hrv() -> None:
    m = map_loinc("80404-7")
    assert m is not None
    assert m.metric == "hrv"
    assert m.scpn_layer == 5


def test_map_loinc_unknown() -> None:
    assert map_loinc("99999-9") is None


def test_map_icd10_depression() -> None:
    m = map_icd10("F32")
    assert m is not None
    assert m.condition == "Major depressive disorder"
    assert m.scpn_layer == 2
    assert 2 in m.layer_deficit_pattern


def test_map_icd10_anxiety() -> None:
    m = map_icd10("F41")
    assert m is not None
    assert m.layer_deficit_pattern[5] == -0.5


def test_condition_profile_ptsd() -> None:
    p = condition_profile("F43.1")
    assert p is not None
    assert p["primary_layer"] == 9


def test_condition_profile_unknown() -> None:
    assert condition_profile("Z99") is None


def test_terminology_keeps_no_second_billing_table() -> None:
    """Procedure codes live only in ``fluctara.clinicalcert.reference``.

    The table that stood here had invented rates, the deleted code 97532 and codes
    assigned by session length.
    """
    assert not hasattr(fluctara.clinical.terminology, "CPT_CODES")
    assert not hasattr(fluctara.clinical.terminology, "applicable_cpt_codes")
    assert "applicable_cpt_codes" not in fluctara.clinical.__all__
