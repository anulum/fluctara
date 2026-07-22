# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Terminology

from __future__ import annotations

from fluctara.clinical.terminology import (
    applicable_cpt_codes,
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


def test_cpt_codes_30min() -> None:
    codes = applicable_cpt_codes(30.0)
    code_ids = [c["code"] for c in codes]
    assert "90901" in code_ids
    assert "90875" in code_ids


def test_cpt_codes_45min() -> None:
    codes = applicable_cpt_codes(45.0)
    code_ids = [c["code"] for c in codes]
    assert "90876" in code_ids


def test_cpt_codes_short() -> None:
    codes = applicable_cpt_codes(10.0)
    assert len(codes) == 0
