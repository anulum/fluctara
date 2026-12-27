# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optical fNIRS Prahl (1999) MBLL and SNIRF v1.1 Unit Tests
"""Unit tests for Prahl (1999) MBLL, short-separation regression, and lazy-h5py SNIRF v1.1."""

from __future__ import annotations

import hashlib
import importlib
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fluctara.devices.optical import (
    EXTINCTION_COEFFICIENTS_CM_INV_M_INV,
    PRAHL_1999_650_950_SHA256,
    PRAHL_1999_RETRIEVED_DATE,
    PRAHL_1999_SOURCE_URL,
    REQUIRED_SNIRF_METADATA_TAGS,
    SNIRF_FORMAT_VERSION,
    SnirfHdf5UnavailableError,
    SnirfMeasurementChannel,
    SnirfRecording,
    SnirfStimulus,
    compute_mbll,
    differential_pathlength_factor,
    extinction_coefficients,
    extract_snirf_metadata_strings,
    get_optical_device_profile,
    list_optical_device_profiles,
    read_snirf,
    regress_short_separation,
    write_snirf,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _default_snirf_tags(subject_id: str = "raw-subject-1") -> dict[str, str]:
    return {
        "SubjectID": subject_id,
        "MeasurementDate": "2026-12-06",
        "MeasurementTime": "12:00:00Z",
        "LengthUnit": "mm",
        "TimeUnit": "s",
        "FrequencyUnit": "Hz",
    }


def _sample_snirf(
    *,
    subject_id: str = "raw-subject-1",
    extra_tags: dict[str, str] | None = None,
    with_stim: bool = True,
) -> SnirfRecording:
    tags = _default_snirf_tags(subject_id=subject_id)
    if extra_tags:
        tags.update(extra_tags)
    stimuli = (
        (SnirfStimulus(name="task_block", data=((1.0, 10.0, 1.0), (20.0, 10.0, 1.0))),)
        if with_stim
        else ()
    )
    return SnirfRecording(
        metadata_tags=tags,
        wavelengths_nm=(760.0, 850.0),
        source_pos_3d=((0.0, 0.0, 0.0),),
        detector_pos_3d=((30.0, 0.0, 0.0), (8.0, 0.0, 0.0)),
        source_labels=("S1",),
        detector_labels=("D1", "D2"),
        time_s=(0.0, 0.1, 0.2, 0.3),
        data_time_series=(
            (1.0, 1.0, 1.0, 1.0),
            (0.98, 0.99, 0.995, 0.996),
            (0.95, 0.97, 0.99, 0.992),
            (0.97, 0.98, 0.993, 0.995),
        ),
        measurement_list=(
            SnirfMeasurementChannel(source_index=1, detector_index=1, wavelength_index=1),
            SnirfMeasurementChannel(source_index=1, detector_index=1, wavelength_index=2),
            SnirfMeasurementChannel(source_index=1, detector_index=2, wavelength_index=1),
            SnirfMeasurementChannel(source_index=1, detector_index=2, wavelength_index=2),
        ),
        stimuli=stimuli,
    )


def test_prahl_1999_table_exact_omlc_values_and_gowerlabs_lumo_735_850_inversion() -> None:
    """Extinction table matches Prahl (1999) OMLC 2 nm grid and recovers LUMO 735/850 nm exactly."""
    assert PRAHL_1999_SOURCE_URL == "https://omlc.org/spectra/hemoglobin/summary.html"
    assert PRAHL_1999_RETRIEVED_DATE == "2026-12-06"
    assert len(EXTINCTION_COEFFICIENTS_CM_INV_M_INV) == 151
    expected_grid = tuple(float(wl) for wl in range(650, 952, 2))
    assert tuple(sorted(EXTINCTION_COEFFICIENTS_CM_INV_M_INV)) == expected_grid
    assert 735.0 not in EXTINCTION_COEFFICIENTS_CM_INV_M_INV
    assert 785.0 not in EXTINCTION_COEFFICIENTS_CM_INV_M_INV

    # Verify exact SHA-256 over the canonical 151-row 650-950 nm Prahl OMLC table
    canonical_lines: list[str] = []
    for wl in expected_grid:
        eps_o, eps_r = EXTINCTION_COEFFICIENTS_CM_INV_M_INV[wl]
        o_txt = str(int(eps_o)) if eps_o.is_integer() else f"{eps_o:g}"
        r_txt = str(int(eps_r)) if eps_r.is_integer() else f"{eps_r:g}"
        canonical_lines.append(f"{int(wl)}\t{o_txt}\t{r_txt}")
    actual_sha = hashlib.sha256("\n".join(canonical_lines).encode("utf-8")).hexdigest()
    assert actual_sha == PRAHL_1999_650_950_SHA256

    # Explicit Prahl (1999) spot assertions on key fNIRS wavelengths
    spot_checks: dict[float, tuple[float, float]] = {
        710.0: (314.0, 1540.48),
        720.0: (348.0, 1325.88),
        734.0: (407.6, 1102.2),
        736.0: (418.8, 1101.76),
        760.0: (586.0, 1548.52),
        784.0: (730.8, 996.72),
        786.0: (740.0, 957.36),
        790.0: (756.0, 890.8),
        808.0: (856.0, 723.52),
        850.0: (1058.0, 691.32),
        890.0: (1178.0, 743.6),
        910.0: (1214.0, 774.56),
        920.0: (1224.0, 777.36),
        930.0: (1222.0, 763.84),
    }
    for wl, expected_pair in spot_checks.items():
        assert extinction_coefficients(wl) == expected_pair

    # Non-grid wavelengths interpolate strictly between Prahl's adjacent 2 nm rows
    assert extinction_coefficients(735.0) == pytest.approx((413.2, 1101.98), abs=1e-12)
    assert extinction_coefficients(785.0) == pytest.approx((735.4, 977.04), abs=1e-12)

    # Gowerlabs LUMO 735/850 nm forward synthesis from Prahl's exact values recovers
    # +1.000 / -0.400 uM without the 3% HbR bias.
    sep_mm = 30.0
    d_cm = sep_mm / 10.0
    dpf_735 = differential_pathlength_factor(735.0, age_years=30.0)
    dpf_850 = differential_pathlength_factor(850.0, age_years=30.0)
    true_o, true_r = 1.0, -0.4
    dod_735 = (413.2 * (true_o * 1e-6) + 1101.98 * (true_r * 1e-6)) * d_cm * dpf_735
    dod_850 = (1058.0 * (true_o * 1e-6) + 691.32 * (true_r * 1e-6)) * d_cm * dpf_850
    lumo_res = compute_mbll(
        (735.0, 850.0),
        ((1.0, 1.0), (10.0 ** (-dod_735), 10.0 ** (-dod_850))),
        separation_mm=sep_mm,
        baseline_intensities=(1.0, 1.0),
        age_years=30.0,
    )
    assert lumo_res.hbo2_umol_l[1] == pytest.approx(1.0, abs=1e-9)
    assert lumo_res.hbr_umol_l[1] == pytest.approx(-0.4, abs=1e-9)
    assert lumo_res.hbt_umol_l[1] == pytest.approx(0.6, abs=1e-9)


def test_mbll_analytical_inversion_within_1e_9_and_interpolated_wavelengths() -> None:
    """Analytical forward-model intensities invert back to exact Δ[HbO2], Δ[HbR] (< 1e-9)."""
    wavelengths = (760.0, 850.0)
    sep_mm = 30.0
    d_cm = sep_mm / 10.0
    dpf = (
        differential_pathlength_factor(760.0, age_years=30.0),
        differential_pathlength_factor(850.0, age_years=30.0),
    )
    assert 5.0 < dpf[0] < 7.5
    assert 4.5 < dpf[1] < 6.5

    # Exact linear interpolation midpoint between adjacent 2 nm Prahl rows (760 and 762 nm)
    o760, r760 = extinction_coefficients(760.0)
    o762, r762 = extinction_coefficients(762.0)
    o761, r761 = extinction_coefficients(761.0)
    assert o761 == pytest.approx(0.5 * (o760 + o762), abs=1e-12)
    assert r761 == pytest.approx(0.5 * (r760 + r762), abs=1e-12)

    true_hbo2_umol = (0.0, 4.25, -1.75)
    true_hbr_umol = (0.0, -1.60, 0.85)
    baseline = (100.0, 120.0)

    intensities: list[tuple[float, float]] = []
    for o_u, r_u in zip(true_hbo2_umol, true_hbr_umol, strict=True):
        row: list[float] = []
        for wl, d_val, i0 in zip(wavelengths, dpf, baseline, strict=True):
            eps_o, eps_r = extinction_coefficients(wl)
            dod = (eps_o * (o_u * 1e-6) + eps_r * (r_u * 1e-6)) * d_cm * d_val
            row.append(i0 * (10.0 ** (-dod)))
        intensities.append((row[0], row[1]))

    res = compute_mbll(
        wavelengths,
        intensities,
        separation_mm=sep_mm,
        baseline_intensities=baseline,
        age_years=30.0,
    )
    for idx in range(len(true_hbo2_umol)):
        assert res.hbo2_umol_l[idx] == pytest.approx(true_hbo2_umol[idx], abs=1e-9)
        assert res.hbr_umol_l[idx] == pytest.approx(true_hbr_umol[idx], abs=1e-9)
        assert res.hbt_umol_l[idx] == pytest.approx(
            true_hbo2_umol[idx] + true_hbr_umol[idx], abs=1e-9
        )

    res_3wl = compute_mbll(
        (735.0, 808.0, 850.0),
        ((1.0, 1.0, 1.0), (0.98, 0.99, 0.97)),
        separation_mm=30.0,
        dpf_per_wavelength=(6.0, 5.8, 5.5),
    )
    assert len(res_3wl.hbo2_umol_l) == 2


def test_mbll_and_short_separation_regression_and_refusals() -> None:
    """Short-separation OLS cancels pure scalp artefact (< 1e-12) and validates all refusals."""
    t = np.linspace(0.0, 2.0 * math.pi, 64, endpoint=False)
    scalp = np.sin(3.0 * t) + 0.4 * np.cos(7.0 * t)
    cortical_dc = 2.5
    long_sig = [float(cortical_dc + 1.8 * s) for s in scalp]
    cleaned = regress_short_separation(
        long_sig,
        [[float(s) for s in scalp]],
        short_separations_mm=[8.0],
    )
    for val in cleaned:
        assert val == pytest.approx(cortical_dc, abs=1e-12)

    with pytest.raises(ValueError, match="wavelength_nm"):
        extinction_coefficients(600.0)
    with pytest.raises(ValueError, match="wavelength_nm"):
        differential_pathlength_factor(990.0)
    with pytest.raises(ValueError, match="age_years"):
        differential_pathlength_factor(760.0, age_years=0.5)
    with pytest.raises(ValueError, match="At least two wavelengths"):
        compute_mbll((760.0,), ((1.0,),))
    with pytest.raises(ValueError, match="separation_mm"):
        compute_mbll((760.0, 850.0), ((1.0, 1.0),), separation_mm=-5.0)
    with pytest.raises(ValueError, match="at least one sample"):
        compute_mbll((760.0, 850.0), ())
    with pytest.raises(ValueError, match="match the wavelength count"):
        compute_mbll((760.0, 850.0), ((1.0,),))
    with pytest.raises(ValueError, match="strictly positive finite"):
        compute_mbll((760.0, 850.0), ((0.0, 1.0),))
    with pytest.raises(ValueError, match="baseline_intensities must match"):
        compute_mbll((760.0, 850.0), ((1.0, 1.0),), baseline_intensities=(1.0,))
    with pytest.raises(ValueError, match="baseline_intensities must be strictly positive"):
        compute_mbll((760.0, 850.0), ((1.0, 1.0),), baseline_intensities=(-1.0, 1.0))
    with pytest.raises(ValueError, match="dpf_per_wavelength must match"):
        compute_mbll((760.0, 850.0), ((1.0, 1.0),), dpf_per_wavelength=(6.0,))
    with pytest.raises(ValueError, match="dpf_per_wavelength values must be positive"):
        compute_mbll((760.0, 850.0), ((1.0, 1.0),), dpf_per_wavelength=(6.0, 0.0))
    with pytest.raises(ValueError, match="singular"):
        compute_mbll((760.0, 760.0), ((1.0, 1.0), (0.99, 0.99)))

    with pytest.raises(ValueError, match="at least two samples"):
        regress_short_separation([1.0], [[1.0]])
    with pytest.raises(ValueError, match="At least one short-separation"):
        regress_short_separation([1.0, 2.0], [])
    with pytest.raises(ValueError, match="short_separations_mm must match"):
        regress_short_separation([1.0, 2.0], [[0.5, 0.6]], short_separations_mm=[8.0, 9.0])
    with pytest.raises(ValueError, match="Short-separation channels must be within"):
        regress_short_separation([1.0, 2.0], [[0.5, 0.6]], short_separations_mm=[25.0])
    with pytest.raises(ValueError, match="long_channel values must be finite"):
        regress_short_separation([1.0, math.nan], [[0.5, 0.6]])
    with pytest.raises(ValueError, match="match long_channel length"):
        regress_short_separation([1.0, 2.0], [[0.5]])
    with pytest.raises(ValueError, match="Short-separation channel values must be finite"):
        regress_short_separation([1.0, 2.0], [[0.5, math.inf]])


def test_optical_device_profiles_catalogue_and_lookup() -> None:
    """All six optical families are registered honestly as unqualified LSL profiles."""
    profiles = list_optical_device_profiles()
    assert len(profiles) == 6
    assert all(p.qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED" for p in profiles)
    assert get_optical_device_profile("artinis_brite").modality == "cw_fnirs"
    assert get_optical_device_profile("gowerlabs_lumo").modality == "hd_dot"
    assert get_optical_device_profile("kernel_flow2").modality == "td_fnirs"
    with pytest.raises(KeyError, match="Unknown optical device profile"):
        get_optical_device_profile("nonexistent_device")


def test_snirf_missing_h5py_refusals_and_create_app_without_h5py(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """create_app() and non-HDF5 optical code work without h5py; SNIRF I/O refuses cleanly."""
    probe = """
import sys

class _BlockH5py:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "h5py" or fullname.startswith("h5py."):
            raise ModuleNotFoundError(f"blocked optional dependency: {fullname}")
        return None

sys.meta_path.insert(0, _BlockH5py())

from fastapi.testclient import TestClient
import fluctara.devices.optical
import fluctara.research.bids_nirs
import fluctara.api.v1.optical
from fluctara.server import create_app

app = create_app()
assert app is not None
assert len(fluctara.api.v1.optical.get_optical_profiles()["profiles"]) == 6
client = TestClient(app)
assert client.get("/health").status_code == 200
assert client.get("/api/v1/optical/profiles").status_code == 401
"""
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

    real_import = importlib.import_module

    def _block_h5py(name: str, package: str | None = None) -> Any:
        if name == "h5py":
            raise ImportError("blocked h5py for unit refusal test")
        return real_import(name, package)

    rec = _sample_snirf()
    monkeypatch.setattr(importlib, "import_module", _block_h5py)
    with pytest.raises(SnirfHdf5UnavailableError, match="h5py"):
        write_snirf(tmp_path / "blocked.snirf", rec)
    with pytest.raises(SnirfHdf5UnavailableError, match="h5py"):
        read_snirf(tmp_path / "blocked.snirf")
    with pytest.raises(SnirfHdf5UnavailableError, match="h5py"):
        extract_snirf_metadata_strings(tmp_path / "blocked.snirf")


def test_snirf_metadata_tags_and_constructor_refusals() -> None:
    """All six SNIRF v1.1 required metadata tags, ISO date/time, and case-sensitive units apply."""
    base = _sample_snirf(with_stim=False)
    for req_tag in REQUIRED_SNIRF_METADATA_TAGS:
        incomplete = dict(base.metadata_tags)
        del incomplete[req_tag]
        with pytest.raises(ValueError, match=req_tag):
            SnirfRecording(
                incomplete,
                base.wavelengths_nm,
                base.source_pos_3d,
                base.detector_pos_3d,
                base.source_labels,
                base.detector_labels,
                base.time_s,
                base.data_time_series,
                base.measurement_list,
            )

    for bad_updates, err_pat in (
        ({"MeasurementDate": "20261206"}, "YYYY-MM-DD"),
        ({"MeasurementDate": "2026-02-30"}, "valid calendar date"),
        ({"MeasurementTime": "120000"}, "hh:mm:ss"),
        ({"MeasurementTime": "25:00:00Z"}, "out-of-range"),
        ({"LengthUnit": "MM"}, "LengthUnit"),
        ({"TimeUnit": "S"}, "TimeUnit"),
        ({"FrequencyUnit": "hz"}, "FrequencyUnit"),
    ):
        bad_tags = {**base.metadata_tags, **bad_updates}
        with pytest.raises(ValueError, match=err_pat):
            SnirfRecording(
                bad_tags,
                base.wavelengths_nm,
                base.source_pos_3d,
                base.detector_pos_3d,
                base.source_labels,
                base.detector_labels,
                base.time_s,
                base.data_time_series,
                base.measurement_list,
            )

    with pytest.raises(ValueError, match=">= 1"):
        SnirfMeasurementChannel(0, 1, 1)
    with pytest.raises(ValueError, match="data_type"):
        SnirfMeasurementChannel(1, 1, 1, data_type=0)
    with pytest.raises(ValueError, match="stimulus name"):
        SnirfStimulus(" ", ((0.0, 1.0, 1.0),))
    with pytest.raises(ValueError, match="at least one event"):
        SnirfStimulus("stim", ())
    with pytest.raises(ValueError, match="non-negative onset"):
        SnirfStimulus("stim", ((-1.0, 1.0, 1.0),))

    valid_tags = _default_snirf_tags()
    with pytest.raises(ValueError, match="wavelengths_nm"):
        SnirfRecording(
            valid_tags,
            (),
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            base.time_s,
            base.data_time_series,
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="source_pos_3d"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            (),
            base.detector_labels,
            base.time_s,
            base.data_time_series,
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="detector_pos_3d"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            (),
            base.time_s,
            base.data_time_series,
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="optode coordinates"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            ((math.nan, 0.0, 0.0),),
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            base.time_s,
            base.data_time_series,
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="at least two timestamps"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            (0.0,),
            base.data_time_series[:1],
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="strictly increasing"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            (0.0, 0.0, 0.2, 0.3),
            base.data_time_series,
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="measurement_list"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            base.time_s,
            base.data_time_series,
            (),
        )
    with pytest.raises(ValueError, match="row count"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            base.time_s,
            base.data_time_series[:2],
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="match channel count"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            base.time_s,
            ((1.0,), (1.0,), (1.0,), (1.0,)),
            base.measurement_list,
        )
    with pytest.raises(ValueError, match="exceeds probe dimensions"):
        SnirfRecording(
            valid_tags,
            base.wavelengths_nm,
            base.source_pos_3d,
            base.detector_pos_3d,
            base.source_labels,
            base.detector_labels,
            base.time_s,
            ((1.0,), (1.0,), (1.0,), (1.0,)),
            (SnirfMeasurementChannel(9, 1, 1),),
        )


def test_snirf_v1_1_hdf5_roundtrip_and_corrupt_file_refusals(tmp_path: Path) -> None:
    """Real HDF5 .snirf round-trip preserves all six tags, probe, data, and stimuli."""
    h5py: Any = importlib.import_module("h5py")
    rec = _sample_snirf()
    out_file = write_snirf(tmp_path / "sample.snirf", rec)
    loaded = read_snirf(out_file)
    assert loaded.wavelengths_nm == rec.wavelengths_nm
    assert loaded.source_labels == rec.source_labels
    assert loaded.detector_labels == rec.detector_labels
    assert loaded.time_s == pytest.approx(rec.time_s)
    assert len(loaded.measurement_list) == 4
    assert len(loaded.stimuli) == 1
    assert loaded.stimuli[0].name == "task_block"
    assert loaded.metadata_tags["SubjectID"] == "raw-subject-1"
    assert loaded.metadata_tags["MeasurementTime"] == "12:00:00Z"
    tags = extract_snirf_metadata_strings(out_file)
    assert tags["LengthUnit"] == "mm"
    assert SNIRF_FORMAT_VERSION == "1.1"

    corrupt = tmp_path / "corrupt.snirf"
    corrupt.write_bytes(b"not-hdf5")
    with pytest.raises(ValueError, match="not a readable HDF5"):
        read_snirf(corrupt)
    with pytest.raises(ValueError, match="not a readable HDF5"):
        extract_snirf_metadata_strings(corrupt)

    missing_meta = tmp_path / "no_meta.snirf"
    with h5py.File(missing_meta, "w") as h:
        h.create_group("nirs")
    with pytest.raises(ValueError, match="metaDataTags"):
        extract_snirf_metadata_strings(missing_meta)
    with pytest.raises(ValueError, match="formatVersion"):
        read_snirf(missing_meta)

    bad_ver = tmp_path / "bad_ver.snirf"
    with h5py.File(bad_ver, "w") as h:
        h.create_dataset("formatVersion", data="2.0")
    with pytest.raises(ValueError, match="Unsupported SNIRF"):
        read_snirf(bad_ver)

    no_nirs = tmp_path / "no_nirs.snirf"
    with h5py.File(no_nirs, "w") as h:
        h.create_dataset("formatVersion", data="1.1")
    with pytest.raises(ValueError, match="/nirs"):
        read_snirf(no_nirs)

    no_probe = tmp_path / "no_probe.snirf"
    with h5py.File(no_probe, "w") as h:
        h.create_dataset("formatVersion", data="1.1")
        n = h.create_group("nirs")
        n.create_group("metaDataTags")
    with pytest.raises(ValueError, match="/nirs/probe"):
        read_snirf(no_probe)

    missing_time = tmp_path / "missing_time.snirf"
    write_snirf(missing_time, rec)
    with h5py.File(missing_time, "r+") as h:
        del h["nirs/metaDataTags/MeasurementTime"]
    with pytest.raises(ValueError, match="/nirs/metaDataTags/MeasurementTime"):
        read_snirf(missing_time)

    bad_probe = tmp_path / "bad_probe.snirf"
    write_snirf(bad_probe, rec)
    with h5py.File(bad_probe, "r+") as h:
        del h["nirs/probe/sourcePos3D"]
        h["nirs/probe"].create_dataset("sourcePos3D", data=np.array([[1.0, 2.0]]))
    with pytest.raises(ValueError, match="shape"):
        read_snirf(bad_probe)

    bad_series = tmp_path / "bad_series.snirf"
    write_snirf(bad_series, rec)
    with h5py.File(bad_series, "r+") as h:
        del h["nirs/data1/dataTimeSeries"]
        h["nirs/data1"].create_dataset("dataTimeSeries", data=np.array([1.0, 2.0]))
    with pytest.raises(ValueError, match="2D array"):
        read_snirf(bad_series)

    bad_stim = tmp_path / "bad_stim.snirf"
    write_snirf(bad_stim, rec)
    with h5py.File(bad_stim, "r+") as h:
        del h["nirs/stim1/data"]
        h["nirs/stim1"].create_dataset("data", data=np.array([[1.0, 2.0]]))
    with pytest.raises(ValueError, match="stim1/data"):
        read_snirf(bad_stim)

    int_meta = tmp_path / "int_meta.snirf"
    write_snirf(int_meta, rec)
    with h5py.File(int_meta, "r+") as h:
        h["nirs/metaDataTags"].create_dataset("NumericTag", data=np.int64(42))
    assert extract_snirf_metadata_strings(int_meta)["NumericTag"] == "42"
