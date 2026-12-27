# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multimodal BIDS Physio & Eye-Tracking Tests
"""Unit tests for BIDS v1.11.1 physiological, eye-tracking (PhysioType 'eyetrack'), and export."""

from __future__ import annotations

import gzip
import json
import math
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.research import (
    BIDS_MULTIMODAL_SPEC_VERSION,
    BIDS_SPEC_VERSION,
    DEFAULT_HED_VERSION,
    FLUCTARA_TRIAL_TYPE_HED,
    BidsChannelSpec,
    BidsEegRecording,
    BidsEventRecord,
    BidsExportPolicy,
    BidsEyetrackColumnSpec,
    BidsEyetrackRecording,
    BidsPhysioChannelSpec,
    BidsPhysioRecording,
    BidsStimulusPresentation,
    BidsValidationError,
    ExportPrivacyClassification,
    RecordedEye,
    ResearchConsentError,
    SampleCoordinateSystem,
    build_bids_entity_stem,
    export_bids_eeg_dataset,
    export_bids_multimodal_dataset,
    pseudonymise_bids_subject_id,
    read_bids_eyetrack,
    read_bids_physio,
    read_bounded_gzip_text,
    validate_bids_eeg_dataset,
    validate_bids_multimodal_dataset,
    write_bids_eyetrack,
    write_bids_physio,
)


def _sample_eeg(
    participant_id: str = "subj-alpha",
    *,
    session_label: str | None = None,
    run_label: str | None = None,
    events: tuple[BidsEventRecord, ...] = (),
    trial_type_hed: dict[str, str] | None = None,
    extra_sidecar_metadata: dict[str, Any] | None = None,
) -> BidsEegRecording:
    return BidsEegRecording(
        participant_id=participant_id,
        task_name="entrainment",
        session_label=session_label,
        run_label=run_label,
        sampling_frequency_hz=250.0,
        channels=(
            BidsChannelSpec(name="Fp1", sampling_frequency_hz=250.0),
            BidsChannelSpec(name="O1", sampling_frequency_hz=250.0),
        ),
        samples_uv=((12.5, -8.25), (14.0, -7.5), (10.25, -9.0)),
        events=events,
        trial_type_hed=trial_type_hed or {},
        extra_sidecar_metadata=extra_sidecar_metadata or {},
    )


def _sample_physio(
    participant_id: str = "subj-alpha",
    *,
    recording_label: str | None = "polar",
    modality_dir: Any = "eeg",
    session_label: str | None = None,
    acquisition_label: str | None = None,
    run_label: str | None = None,
    extra_sidecar_metadata: dict[str, Any] | None = None,
) -> BidsPhysioRecording:
    return BidsPhysioRecording(
        participant_id=participant_id,
        task_name="entrainment",
        sampling_frequency_hz=130.0,
        columns=(
            BidsPhysioChannelSpec(name="cardiac", units="mV", description="Lead I ECG"),
            BidsPhysioChannelSpec(name="respiratory", units="au"),
        ),
        samples=((0.12, 0.5), (0.34, 0.55), (-0.1, 0.48)),
        start_time_s=-0.25,
        recording_label=recording_label,
        modality_dir=modality_dir,
        session_label=session_label,
        acquisition_label=acquisition_label,
        run_label=run_label,
        extra_sidecar_metadata=extra_sidecar_metadata or {},
    )


def _sample_eyetrack(
    participant_id: str = "subj-alpha",
    *,
    recording_label: str = "eye1",
    modality_dir: Any = "beh",
    recorded_eye: RecordedEye = RecordedEye.CYCLOPEAN,
    sample_coordinate_system: SampleCoordinateSystem = SampleCoordinateSystem.EYE_IN_HEAD,
    stimulus_presentation: BidsStimulusPresentation | None = None,
    session_label: str | None = None,
    acquisition_label: str | None = None,
    run_label: str | None = None,
    events: tuple[BidsEventRecord, ...] = (),
    trial_type_hed: dict[str, str] | None = None,
    extra_sidecar_metadata: dict[str, Any] | None = None,
    pupil_desc: str = "",
) -> BidsEyetrackRecording:
    return BidsEyetrackRecording(
        participant_id=participant_id,
        task_name="entrainment",
        sampling_frequency_hz=200.0,
        columns=(
            BidsEyetrackColumnSpec(name="timestamp", units="s", description="Tracker clock"),
            BidsEyetrackColumnSpec(name="x_coordinate", units="deg"),
            BidsEyetrackColumnSpec(name="y_coordinate", units="deg"),
            BidsEyetrackColumnSpec(name="pupil_size", units="mm", description=pupil_desc),
        ),
        samples=(
            (0.000, 0.5, -0.25, 3.8),
            (0.005, None, None, None),
            (0.010, 0.75, 0.1, 3.9),
        ),
        start_time_s=0.0,
        recording_label=recording_label,
        modality_dir=modality_dir,
        recorded_eye=recorded_eye,
        sample_coordinate_system=sample_coordinate_system,
        stimulus_presentation=stimulus_presentation,
        session_label=session_label,
        acquisition_label=acquisition_label,
        run_label=run_label,
        events=events,
        trial_type_hed=trial_type_hed or {},
        extra_sidecar_metadata=extra_sidecar_metadata or {},
    )


def test_entity_stem_order_and_constructor_refusals() -> None:
    """Entity stems obey entities.yaml (run before recording) and models refuse invalid values."""
    stem = build_bids_entity_stem(
        "sub-01",
        session_label="01",
        task_name="entrainment",
        acquisition_label="high",
        run_label="02",
        recording_label="polar",
    )
    assert stem == "sub-01_ses-01_task-entrainment_acq-high_run-02_recording-polar"
    with pytest.raises(ValueError, match="subject"):
        build_bids_entity_stem("bad01", task_name="rest")
    with pytest.raises(ValueError, match="task_name"):
        build_bids_entity_stem("sub-01", task_name="bad-task")
    with pytest.raises(ValueError, match="session_label"):
        build_bids_entity_stem("sub-01", task_name="rest", session_label="bad-ses")
    with pytest.raises(ValueError, match="acquisition_label"):
        build_bids_entity_stem("sub-01", task_name="rest", acquisition_label="bad-acq")
    with pytest.raises(ValueError, match="run_label"):
        build_bids_entity_stem("sub-01", task_name="rest", run_label="bad-run")
    with pytest.raises(ValueError, match="recording_label"):
        build_bids_entity_stem("sub-01", task_name="rest", recording_label="bad-rec")

    # StimulusPresentation validation
    sp_vec = BidsStimulusPresentation(screen_distance_m=(0.0, 0.0, 0.65))
    assert sp_vec.to_bids_dict()["ScreenDistance"] == [0.0, 0.0, 0.65]
    with pytest.raises(ValueError, match="3 finite numbers"):
        BidsStimulusPresentation(screen_distance_m=cast(Any, (0.5, 0.6)))
    with pytest.raises(ValueError, match="3 finite numbers"):
        BidsStimulusPresentation(screen_distance_m=(0.0, math.nan, 0.6))
    with pytest.raises(ValueError, match="positive finite number"):
        BidsStimulusPresentation(screen_distance_m=0.0)
    with pytest.raises(ValueError, match="positive finite number"):
        BidsStimulusPresentation(screen_distance_m=cast(Any, True))
    with pytest.raises(ValueError, match="screen_origin"):
        BidsStimulusPresentation(screen_origin=cast(Any, ("top", "middle")))
    with pytest.raises(ValueError, match="screen_resolution_px"):
        BidsStimulusPresentation(screen_resolution_px=cast(Any, (True, 1080)))
    with pytest.raises(ValueError, match="screen_resolution_px"):
        BidsStimulusPresentation(screen_resolution_px=(0, 1080))
    with pytest.raises(ValueError, match="screen_size_m"):
        BidsStimulusPresentation(screen_size_m=(-0.5, 0.3))

    # Column and recording refusals
    with pytest.raises(ValueError, match="column name"):
        BidsPhysioChannelSpec(name="bad\tname", units="mV")
    with pytest.raises(ValueError, match="column units"):
        BidsPhysioChannelSpec(name="cardiac", units=" ")
    with pytest.raises(ValueError, match="column name"):
        BidsEyetrackColumnSpec(name=" ", units="deg")

    valid_cols = (BidsPhysioChannelSpec("cardiac", "mV"),)
    with pytest.raises(ValueError, match="participant_id"):
        BidsPhysioRecording(" ", "task1", 100.0, valid_cols, ((1.0,),))
    with pytest.raises(ValueError, match="task_name"):
        BidsPhysioRecording("p1", "bad-task", 100.0, valid_cols, ((1.0,),))
    with pytest.raises(ValueError, match="session_label"):
        BidsPhysioRecording("p1", "task1", 100.0, valid_cols, ((1.0,),), session_label="bad-ses")
    with pytest.raises(ValueError, match="acquisition_label"):
        BidsPhysioRecording(
            "p1", "task1", 100.0, valid_cols, ((1.0,),), acquisition_label="bad-acq"
        )
    with pytest.raises(ValueError, match="run_label"):
        BidsPhysioRecording("p1", "task1", 100.0, valid_cols, ((1.0,),), run_label="bad-run")
    with pytest.raises(ValueError, match="recording_label"):
        BidsPhysioRecording("p1", "task1", 100.0, valid_cols, ((1.0,),), recording_label="bad-rec")
    with pytest.raises(ValueError, match="modality_dir"):
        BidsPhysioRecording(
            "p1", "task1", 100.0, valid_cols, ((1.0,),), modality_dir=cast(Any, "anat")
        )
    with pytest.raises(ValueError, match="sampling_frequency_hz"):
        BidsPhysioRecording("p1", "task1", 0.0, valid_cols, ((1.0,),))
    with pytest.raises(ValueError, match="start_time_s"):
        BidsPhysioRecording("p1", "task1", 100.0, valid_cols, ((1.0,),), start_time_s=math.nan)
    with pytest.raises(ValueError, match="At least one physiological column"):
        BidsPhysioRecording("p1", "task1", 100.0, (), ((1.0,),))
    with pytest.raises(ValueError, match="unique"):
        BidsPhysioRecording(
            "p1",
            "task1",
            100.0,
            (BidsPhysioChannelSpec("c", "mV"), BidsPhysioChannelSpec("c", "mV")),
            ((1.0, 2.0),),
        )
    with pytest.raises(ValueError, match="At least one physiological sample"):
        BidsPhysioRecording("p1", "task1", 100.0, valid_cols, ())
    with pytest.raises(ValueError, match="match the column count"):
        BidsPhysioRecording("p1", "task1", 100.0, valid_cols, ((1.0, 2.0),))
    with pytest.raises(ValueError, match="finite"):
        BidsPhysioRecording("p1", "task1", 100.0, valid_cols, ((math.inf,),))

    eye_cols = (
        BidsEyetrackColumnSpec("timestamp", "s"),
        BidsEyetrackColumnSpec("x_coordinate", "deg"),
        BidsEyetrackColumnSpec("y_coordinate", "deg"),
    )
    eye_row = ((0.0, 0.1, 0.2),)
    with pytest.raises(ValueError, match="participant_id"):
        BidsEyetrackRecording(" ", "task1", 200.0, eye_cols, eye_row)
    with pytest.raises(ValueError, match="task_name"):
        BidsEyetrackRecording("p1", "bad-task", 200.0, eye_cols, eye_row)
    with pytest.raises(ValueError, match="recording_label"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, eye_row, recording_label="bad-rec")
    with pytest.raises(ValueError, match="modality_dir"):
        BidsEyetrackRecording(
            "p1", "task1", 200.0, eye_cols, eye_row, modality_dir=cast(Any, "eyetrack")
        )
    with pytest.raises(ValueError, match="session_label"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, eye_row, session_label="bad-ses")
    with pytest.raises(ValueError, match="acquisition_label"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, eye_row, acquisition_label="bad-acq")
    with pytest.raises(ValueError, match="run_label"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, eye_row, run_label="bad-run")
    with pytest.raises(ValueError, match="sampling_frequency_hz"):
        BidsEyetrackRecording("p1", "task1", -10.0, eye_cols, eye_row)
    with pytest.raises(ValueError, match="start_time_s"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, eye_row, start_time_s=math.inf)
    with pytest.raises(ValueError, match="eye_tracking_method"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, eye_row, eye_tracking_method=" ")
    with pytest.raises(ValueError, match="stimulus_presentation"):
        BidsEyetrackRecording(
            "p1",
            "task1",
            200.0,
            eye_cols,
            eye_row,
            sample_coordinate_system=SampleCoordinateSystem.GAZE_ON_SCREEN,
        )
    with pytest.raises(ValueError, match="unique"):
        BidsEyetrackRecording(
            "p1",
            "task1",
            200.0,
            (
                BidsEyetrackColumnSpec("timestamp", "s"),
                BidsEyetrackColumnSpec("timestamp", "s"),
                BidsEyetrackColumnSpec("y_coordinate", "deg"),
            ),
            eye_row,
        )
    with pytest.raises(ValueError, match="initial columns"):
        BidsEyetrackRecording(
            "p1",
            "task1",
            200.0,
            (
                BidsEyetrackColumnSpec("x_coordinate", "deg"),
                BidsEyetrackColumnSpec("y_coordinate", "deg"),
                BidsEyetrackColumnSpec("pupil_size", "mm"),
            ),
            eye_row,
        )
    with pytest.raises(ValueError, match="'area' or 'diameter'"):
        _sample_eyetrack(pupil_desc="Raw sensor count")
    with pytest.raises(ValueError, match="At least one eye-tracking sample"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, ())
    with pytest.raises(ValueError, match="match the column count"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, ((0.0, 0.1),))
    with pytest.raises(ValueError, match="timestamp column"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, ((None, 0.1, 0.2),))
    with pytest.raises(ValueError, match="finite numbers or None"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, ((0.0, math.nan, 0.2),))
    with pytest.raises(ValueError, match="trial_type_hed keys"):
        BidsEyetrackRecording("p1", "task1", 200.0, eye_cols, eye_row, trial_type_hed={" ": "Cue"})
    with pytest.raises(ValueError):
        BidsEyetrackRecording(
            "p1", "task1", 200.0, eye_cols, eye_row, trial_type_hed={"blink": "Bad//Tag"}
        )


def test_physio_and_eyetrack_codec_roundtrip_reproducibility_and_refusals(
    tmp_path: Path,
) -> None:
    """Writers produce canonical BIDS v1.11.1 paths and mtime=0 gz; readers check all errors."""
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    phys = _sample_physio(
        recording_label="polar",
        modality_dir="beh",
        session_label="01",
        run_label="02",
        extra_sidecar_metadata={"LeadPlacement": "chest_strap"},
    )
    rel_a = write_bids_physio(dir_a, "sub-01", phys)
    rel_b = write_bids_physio(dir_b, "sub-01", phys)
    assert rel_a == rel_b
    # run-02 MUST precede recording-polar per entities.yaml
    assert (
        rel_a[0]
        == "sub-01/ses-01/beh/sub-01_ses-01_task-entrainment_run-02_recording-polar_physio.tsv.gz"
    )
    gz_a = dir_a / rel_a[0]
    assert gz_a.read_bytes() == (dir_b / rel_b[0]).read_bytes()
    assert gz_a.read_bytes()[4:8] == b"\x00\x00\x00\x00"

    sidecar, rows = read_bids_physio(gz_a)
    assert sidecar["PhysioType"] == "generic"
    assert sidecar["SamplingFrequency"] == 130.0
    assert sidecar["StartTime"] == -0.25
    assert sidecar["Columns"] == ["cardiac", "respiratory"]
    assert sidecar["LeadPlacement"] == "chest_strap"
    assert sidecar["cardiac"]["Description"] == "Lead I ECG"
    assert "Description" not in sidecar["respiratory"]
    for actual_row, expected_row in zip(
        rows, [[0.12, 0.5], [0.34, 0.55], [-0.1, 0.48]], strict=True
    ):
        assert actual_row == pytest.approx(expected_row)

    # Eye-tracking writes *_recording-left_physio.tsv.gz inside beh/ with PhysioType: "eyetrack"
    eye_left = _sample_eyetrack(
        recording_label="left",
        recorded_eye=RecordedEye.LEFT,
        events=(BidsEventRecord(0.2, 0.05, "saccade", "left"),),
        extra_sidecar_metadata={"CalibrationType": "5-point"},
    )
    eye_rel = write_bids_eyetrack(dir_a, "sub-01", eye_left)
    assert eye_rel[0] == "sub-01/beh/sub-01_task-entrainment_recording-left_physio.tsv.gz"
    assert eye_rel[2] == "sub-01/beh/sub-01_task-entrainment_events.tsv"
    eye_sidecar, eye_rows = read_bids_eyetrack(dir_a / eye_rel[0])
    assert eye_sidecar["PhysioType"] == "eyetrack"
    assert eye_sidecar["RecordedEye"] == "left"
    assert eye_sidecar["SampleCoordinateSystem"] == "eye-in-head"
    assert eye_sidecar["pupil_size"]["Description"] == "Pupil diameter"
    assert eye_sidecar["CalibrationType"] == "5-point"
    assert "ScreenCoordinateUnits" not in eye_sidecar
    assert eye_rows == [[0.0, 0.5, -0.25, 3.8], [0.005, None, None, None], [0.01, 0.75, 0.1, 3.9]]
    ev_header = (dir_a / eye_rel[2]).read_text(encoding="utf-8").splitlines()[0]
    assert ev_header == "onset\tduration\ttrial_type\tvalue"

    # Second recording into same beh/ merges task events & upgrades to HED + StimulusPresentation
    eye_right = _sample_eyetrack(
        recording_label="right",
        recorded_eye=RecordedEye.RIGHT,
        sample_coordinate_system=SampleCoordinateSystem.GAZE_ON_SCREEN,
        stimulus_presentation=BidsStimulusPresentation(),
        events=(
            BidsEventRecord(0.1, 0.05, "blink", "1", hed="Action, Blink"),
            BidsEventRecord(0.5, 0.1, "fixation", "2", hed="Visual-presentation"),
        ),
        trial_type_hed={"fixation": "Action, Fixate"},
        pupil_desc="Pupil area in mm^2",
    )
    # Seed an extra key in existing events.json to cover sidecar preservation
    ev_json_path = dir_a / eye_rel[3]
    seeded = json.loads(ev_json_path.read_text(encoding="utf-8"))
    seeded["CustomNote"] = "preserved"
    # Plain eye-in-head recording with no events or stimulus_presentation writes 2 files only
    eye_bare = _sample_eyetrack(recording_label="bare", recorded_eye=RecordedEye.CYCLOPEAN)
    bare_rel = write_bids_eyetrack(dir_b, "sub-01", eye_bare)
    assert len(bare_rel) == 2

    # Merging when existing events.json is non-dict or contains non-string HED values is safe
    seeded["trial_type"] = {"Description": "Cat", "HED": {"saccade": "Action, Saccade", "bad": 42}}
    ev_json_path.write_text(json.dumps(seeded), encoding="utf-8")

    eye_right_rel = write_bids_eyetrack(dir_a, "sub-01", eye_right)
    assert eye_right_rel[0] == "sub-01/beh/sub-01_task-entrainment_recording-right_physio.tsv.gz"
    ev_lines = (dir_a / eye_right_rel[2]).read_text(encoding="utf-8").splitlines()
    assert ev_lines[0] == "onset\tduration\ttrial_type\tvalue\tHED"
    assert len(ev_lines) == 4
    # Canonical blink HED moves to sidecar trial_type.HED and is deduplicated from row HED;
    # distinct row-level modifiers such as Visual-presentation remain on the row.
    assert ev_lines[1].endswith("\tn/a")
    assert ev_lines[3].endswith("\tVisual-presentation")
    merged_ev_json = json.loads(ev_json_path.read_text(encoding="utf-8"))
    assert "HED" not in merged_ev_json
    assert merged_ev_json["CustomNote"] == "preserved"
    assert merged_ev_json["trial_type"]["HED"]["saccade"] == "Action, Saccade"
    assert merged_ev_json["trial_type"]["HED"]["fixation"] == "Action, Fixate"
    assert merged_ev_json["trial_type"]["HED"]["blink"] == "Action, Blink"
    assert merged_ev_json["StimulusPresentation"]["ScreenOrigin"] == ["top", "left"]

    # Non-dict existing events.json falls back cleanly during merge
    ev_json_path.write_text("[]", encoding="utf-8")
    eye_third = _sample_eyetrack(
        recording_label="eye3",
        recorded_eye=RecordedEye.CYCLOPEAN,
        events=(BidsEventRecord(0.3, 0.02, "blink", "3", hed=None),),
    )
    write_bids_eyetrack(dir_a, "sub-01", eye_third)
    assert len((dir_a / eye_right_rel[2]).read_text(encoding="utf-8").splitlines()) == 5
    assert "value" in json.loads(ev_json_path.read_text(encoding="utf-8"))

    # Bounded gzip reader errors
    corrupt_gz = tmp_path / "corrupt.tsv.gz"
    corrupt_gz.write_bytes(b"not-a-gzip-stream")
    with pytest.raises(ValueError, match="corrupt or unreadable"):
        read_bounded_gzip_text(corrupt_gz)
    big_gz = tmp_path / "big.tsv.gz"
    with gzip.open(big_gz, "wb") as handle:
        handle.write(b"a" * 2048)
    with pytest.raises(ValueError, match="exceeds maximum decompressed size"):
        read_bounded_gzip_text(big_gz, max_bytes=128)
    bad_utf8_gz = tmp_path / "bad_utf8.tsv.gz"
    with gzip.open(bad_utf8_gz, "wb") as handle:
        handle.write(b"\xff\xfe\xfd")
    with pytest.raises(ValueError, match="not valid UTF-8"):
        read_bounded_gzip_text(bad_utf8_gz)

    # read_bids_physio failure branches
    with pytest.raises(ValueError, match="_physio.tsv.gz"):
        read_bids_physio(tmp_path / "wrong.tsv.gz")
    orphan_phys = tmp_path / "sub-01_task-t_physio.tsv.gz"
    with gzip.open(orphan_phys, "wb") as handle:
        handle.write(b"1.0\n")
    with pytest.raises(ValueError, match="Missing matching physiological sidecar"):
        read_bids_physio(orphan_phys)
    phys_jsn = tmp_path / "sub-01_task-t_physio.json"
    phys_jsn.write_text("{bad", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        read_bids_physio(orphan_phys)
    phys_jsn.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="Columns"):
        read_bids_physio(orphan_phys)
    phys_jsn.write_text(json.dumps({"Columns": ["a", "b"]}), encoding="utf-8")
    with gzip.open(orphan_phys, "wb") as handle:
        handle.write(b"\n")
    with pytest.raises(ValueError, match="no physiological sample rows"):
        read_bids_physio(orphan_phys)
    with gzip.open(orphan_phys, "wb") as handle:
        handle.write(b"1.0\n")
    with pytest.raises(ValueError, match="expected 2"):
        read_bids_physio(orphan_phys)
    with gzip.open(orphan_phys, "wb") as handle:
        handle.write(b"1.0\tnope\n")
    with pytest.raises(ValueError, match="non-numeric"):
        read_bids_physio(orphan_phys)
    with gzip.open(orphan_phys, "wb") as handle:
        handle.write(b"1.0\tnan\n")
    with pytest.raises(ValueError, match="non-finite"):
        read_bids_physio(orphan_phys)

    # read_bids_eyetrack failure branches
    with pytest.raises(ValueError, match="_physio.tsv.gz"):
        read_bids_eyetrack(tmp_path / "wrong.tsv.gz")
    with pytest.raises(ValueError, match="recording-"):
        read_bids_eyetrack(tmp_path / "sub-01_task-t_physio.tsv.gz")
    orphan_eye = tmp_path / "sub-01_task-t_recording-eye1_physio.tsv.gz"
    with gzip.open(orphan_eye, "wb") as handle:
        handle.write(b"0.0\t1.0\t2.0\n")
    with pytest.raises(ValueError, match="Missing matching eye-tracking sidecar"):
        read_bids_eyetrack(orphan_eye)
    eye_jsn = tmp_path / "sub-01_task-t_recording-eye1_physio.json"
    eye_jsn.write_text("{bad", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        read_bids_eyetrack(orphan_eye)
    eye_jsn.write_text(json.dumps({"PhysioType": "generic"}), encoding="utf-8")
    with pytest.raises(ValueError, match="PhysioType 'eyetrack'"):
        read_bids_eyetrack(orphan_eye)
    eye_jsn.write_text(json.dumps({"PhysioType": "eyetrack", "Columns": 123}), encoding="utf-8")
    with pytest.raises(ValueError, match="Columns"):
        read_bids_eyetrack(orphan_eye)
    eye_jsn.write_text(
        json.dumps({"PhysioType": "eyetrack", "Columns": ["x_coordinate", "y_coordinate", "z"]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="timestamp"):
        read_bids_eyetrack(orphan_eye)
    eye_jsn.write_text(
        json.dumps(
            {
                "PhysioType": "eyetrack",
                "Columns": ["timestamp", "x_coordinate", "y_coordinate"],
            }
        ),
        encoding="utf-8",
    )
    with gzip.open(orphan_eye, "wb") as handle:
        handle.write(b"   \n")
    with pytest.raises(ValueError, match="no eye-tracking sample rows"):
        read_bids_eyetrack(orphan_eye)
    with gzip.open(orphan_eye, "wb") as handle:
        handle.write(b"0.0\t1.0\n")
    with pytest.raises(ValueError, match="expected 3"):
        read_bids_eyetrack(orphan_eye)
    with gzip.open(orphan_eye, "wb") as handle:
        handle.write(b"n/a\t1.0\t2.0\n")
    with pytest.raises(ValueError, match="timestamp column must not be 'n/a'"):
        read_bids_eyetrack(orphan_eye)
    with gzip.open(orphan_eye, "wb") as handle:
        handle.write(b"0.0\tbad\t2.0\n")
    with pytest.raises(ValueError, match="invalid cell"):
        read_bids_eyetrack(orphan_eye)
    with gzip.open(orphan_eye, "wb") as handle:
        handle.write(b"0.0\tinf\t2.0\n")
    with pytest.raises(ValueError, match="non-finite"):
        read_bids_eyetrack(orphan_eye)


def test_multimodal_bids_export_eeg_physio_eyetrack_hed_and_version_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Combined multimodal export produces BIDS v1.11.1; pure EEG stays v1.9.0; 1.9.0+eye fails."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")
    consented = "alice-consented"
    withdrawn = "bob-withdrawn"
    out_dir = tmp_path / "multimodal_bids"

    manifest = export_bids_eeg_dataset(
        [
            _sample_eeg(
                consented,
                session_label="01",
                run_label="02",
                events=(
                    BidsEventRecord(0.0, 0.2, "stimulus_onset", "40Hz", hed="Visual-presentation"),
                    BidsEventRecord(1.0, 0.1, "phase_lock", "0.9", hed=None),
                ),
                trial_type_hed={
                    "stimulus_onset": FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"],
                    "phase_lock": FLUCTARA_TRIAL_TYPE_HED["phase_lock"],
                },
            ),
            _sample_eeg(withdrawn),
        ],
        out_dir,
        policy=BidsExportPolicy(study_name="Multimodal Study"),
        consent_checker=lambda pid: pid == consented,
        physio_recordings=[
            _sample_physio(consented, session_label="01", run_label="02", modality_dir="beh"),
            _sample_physio(withdrawn),
        ],
        eyetrack_recordings=[
            _sample_eyetrack(
                consented,
                session_label="01",
                run_label="02",
                modality_dir="eeg",
                sample_coordinate_system=SampleCoordinateSystem.GAZE_ON_SCREEN,
                stimulus_presentation=BidsStimulusPresentation(),
                events=(BidsEventRecord(0.25, 0.05, "blink", "1", hed="Action, Blink"),),
            )
        ],
    )

    assert manifest.validation.valid is True
    assert manifest.bids_version == BIDS_MULTIMODAL_SPEC_VERSION
    assert manifest.excluded_without_consent == 2
    assert len(manifest.exported_subjects) == 1

    desc = json.loads((out_dir / "dataset_description.json").read_text(encoding="utf-8"))
    assert desc["BIDSVersion"] == BIDS_MULTIMODAL_SPEC_VERSION
    assert desc["HEDVersion"] == DEFAULT_HED_VERSION

    sub_id = pseudonymise_bids_subject_id(consented)
    assert list(out_dir.glob(f"{sub_id}/ses-01/beh/*_run-02_recording-polar_physio.tsv.gz"))
    assert list(out_dir.glob(f"{sub_id}/ses-01/eeg/*_run-02_recording-eye1_physio.tsv.gz"))
    assert not list(out_dir.glob("**/eyetrack/**"))
    assert validate_bids_multimodal_dataset(out_dir).valid is True

    # Explicit BIDSVersion 1.9.0 with eye-tracking MUST fail closed before staging
    with pytest.raises(ValueError, match="predates BIDS eye-tracking support"):
        export_bids_multimodal_dataset(
            tmp_path / "bad_ver_eye",
            policy=BidsExportPolicy(study_name="Legacy Version", bids_version=BIDS_SPEC_VERSION),
            consent_checker=lambda _pid: True,
            eyetrack_recordings=[_sample_eyetrack("p1")],
        )

    # Physio-only and eye-tracking-only exports
    phys_only_dir = tmp_path / "physio_only"
    phys_manifest = export_bids_multimodal_dataset(
        phys_only_dir,
        policy=BidsExportPolicy(study_name="Physio Only"),
        consent_checker=lambda _pid: True,
        physio_recordings=[_sample_physio("p1", modality_dir="beh")],
    )
    assert phys_manifest.validation.valid is True
    assert not validate_bids_eeg_dataset(phys_only_dir).valid

    eye_only_dir = tmp_path / "eye_only"
    eye_manifest = export_bids_multimodal_dataset(
        eye_only_dir,
        policy=BidsExportPolicy(
            study_name="Eye Only",
            classification=ExportPrivacyClassification.PERSONAL_DATA_IDENTIFIED,
        ),
        consent_checker=lambda _pid: True,
        eyetrack_recordings=[
            _sample_eyetrack(
                "subject01",
                modality_dir="beh",
                events=(BidsEventRecord(0.0, 0.1, "blink", hed="Action, Blink"),),
            )
        ],
        pseudonymise_subjects=False,
    )
    assert eye_manifest.validation.valid is True
    assert eye_manifest.exported_subjects == ("sub-subject01",)

    with pytest.raises(ResearchConsentError, match="consent"):
        export_bids_multimodal_dataset(
            tmp_path / "no_consent",
            policy=BidsExportPolicy(study_name="No Consent"),
            consent_checker=lambda _pid: False,
            physio_recordings=[_sample_physio("p1")],
        )

    with pytest.raises(BidsValidationError, match="Email pattern"):
        export_bids_multimodal_dataset(
            tmp_path / "pii_leak",
            policy=BidsExportPolicy(study_name="Leak"),
            consent_checker=lambda _pid: True,
            physio_recordings=[
                _sample_physio("p1", extra_sidecar_metadata={"Note": "leak@example.org"})
            ],
        )


def test_eyetrack_under_bids_1_9_0_refused_early_before_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Eye tracking under BIDSVersion 1.9.0 raises ValueError before staging begins."""
    import fluctara.research.bids_export as bids_export_mod

    monkeypatch.setenv("FLUCTARA_ENV", "development")

    def _forbid_staging(*_args: object, **_kwargs: object) -> list[str]:
        raise AssertionError("staging must not start when eye-tracking is refused under 1.9.0")

    monkeypatch.setattr(bids_export_mod, "_write_dataset_header", _forbid_staging)
    policy_190 = BidsExportPolicy(study_name="Legacy 1.9.0", bids_version=BIDS_SPEC_VERSION)

    out_multi = tmp_path / "early_refusal_multi"
    with pytest.raises(ValueError, match="predates BIDS eye-tracking support") as exc_multi:
        export_bids_multimodal_dataset(
            out_multi,
            policy=policy_190,
            consent_checker=lambda _pid: True,
            eyetrack_recordings=[_sample_eyetrack("p1")],
        )
    assert type(exc_multi.value) is ValueError
    assert not out_multi.exists()
    assert not list(tmp_path.glob(".bids-staging-*"))

    out_eeg = tmp_path / "early_refusal_eeg"
    with pytest.raises(ValueError, match="predates BIDS eye-tracking support") as exc_eeg:
        export_bids_eeg_dataset(
            [_sample_eeg("p1")],
            out_eeg,
            policy=policy_190,
            consent_checker=lambda _pid: True,
            eyetrack_recordings=[_sample_eyetrack("p1")],
        )
    assert type(exc_eeg.value) is ValueError
    assert not out_eeg.exists()
    assert not list(tmp_path.glob(".bids-staging-*"))


def test_multimodal_blink_sidecar_hed_and_zero_hed_warnings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Co-recorded blink events populate trial_type.HED without row repetition or HED warnings."""
    import os
    import subprocess

    from fluctara.research.bids_hed import validate_events_hed_files
    from fluctara.research.bids_multimodal_validation import (
        extract_official_validator_errors,
        extract_official_validator_hed_warnings,
    )

    monkeypatch.setenv("FLUCTARA_ENV", "development")
    out_dir = tmp_path / "multimodal_blink_hed"
    out_dir.mkdir()
    export_bids_multimodal_dataset(
        out_dir,
        policy=BidsExportPolicy(study_name="Multimodal Blink HED"),
        consent_checker=lambda _pid: True,
        eeg_recordings=(
            _sample_eeg(
                "alice-consented",
                session_label="01",
                run_label="02",
                events=(
                    BidsEventRecord(0.0, 0.2, "stimulus_onset", "40Hz", hed="Visual-presentation"),
                    BidsEventRecord(1.0, 0.1, "phase_lock", "0.9", hed=None),
                ),
                trial_type_hed={
                    "stimulus_onset": FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"],
                    "phase_lock": FLUCTARA_TRIAL_TYPE_HED["phase_lock"],
                },
                extra_sidecar_metadata={"InstitutionName": "Anulum"},
            ),
        ),
        physio_recordings=(
            _sample_physio(
                "alice-consented", session_label="01", run_label="02", modality_dir="beh"
            ),
        ),
        eyetrack_recordings=(
            _sample_eyetrack(
                "alice-consented",
                session_label="01",
                run_label="02",
                modality_dir="eeg",
                sample_coordinate_system=SampleCoordinateSystem.GAZE_ON_SCREEN,
                stimulus_presentation=BidsStimulusPresentation(),
                events=(BidsEventRecord(0.25, 0.05, "blink", "1", hed="Action, Blink"),),
            ),
        ),
        extra_bidsignore=("*.tmp",),
    )

    ev_json = next(out_dir.glob("sub-*/ses-01/eeg/*_run-02_events.json"))
    ev_tsv = next(out_dir.glob("sub-*/ses-01/eeg/*_run-02_events.tsv"))
    sidecar = json.loads(ev_json.read_text(encoding="utf-8"))
    assert sidecar["trial_type"]["HED"]["blink"] == "Action, Blink"
    assert (
        sidecar["trial_type"]["HED"]["stimulus_onset"] == FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"]
    )
    assert sidecar["trial_type"]["HED"]["phase_lock"] == FLUCTARA_TRIAL_TYPE_HED["phase_lock"]

    tsv_lines = ev_tsv.read_text(encoding="utf-8").splitlines()
    blink_lines = [line for line in tsv_lines[1:] if "\tblink\t" in line]
    assert len(blink_lines) == 1
    assert blink_lines[0].endswith("\tn/a")

    uses_hed, hed_errors = validate_events_hed_files(ev_tsv, ev_json)
    assert uses_hed is True
    assert hed_errors == []

    # When official Deno bids-validator is configured, verify 0 errors and 0 HED_WARNING issues.
    validator_bin = os.environ.get("FLUCTARA_BIDS_VALIDATOR_BIN")
    if validator_bin:
        proc = subprocess.run(
            [validator_bin, "--json", str(out_dir)],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        raw = proc.stdout if proc.stdout.strip() else proc.stderr
        payload = json.loads(raw[raw.index("{") :])
        assert extract_official_validator_errors(payload) == []
        assert extract_official_validator_hed_warnings(payload) == []

    # Negative controls on exported dataset: removing blink from sidecar -> SIDECAR_KEY_MISSING
    orig_json = ev_json.read_text(encoding="utf-8")
    broken_sidecar = json.loads(orig_json)
    del broken_sidecar["trial_type"]["HED"]["blink"]
    ev_json.write_text(json.dumps(broken_sidecar), encoding="utf-8")
    _, missing_errs = validate_events_hed_files(ev_tsv, ev_json)
    assert any("SIDECAR_KEY_MISSING" in err and "'blink'" in err for err in missing_errs)
    ev_json.write_text(orig_json, encoding="utf-8")

    # Duplicating Action, Blink into row HED alongside sidecar -> TAG_EXPRESSION_REPEATED
    orig_tsv = ev_tsv.read_text(encoding="utf-8")
    ev_tsv.write_text(
        orig_tsv.replace("\tblink\t1\tn/a", "\tblink\t1\tAction, Blink"),
        encoding="utf-8",
    )
    _, repeat_errs = validate_events_hed_files(ev_tsv, ev_json)
    assert any("TAG_EXPRESSION_REPEATED" in err and "'blink'" in err for err in repeat_errs)
    ev_tsv.write_text(orig_tsv, encoding="utf-8")
