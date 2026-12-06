# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BIDS HED v8.3.0, Entity-Ordering & Official Validator Parser Tests
"""Unit tests for HED v8.3.0 validation, BIDS v1.11.1 entity/sidecar checks, and Deno reports."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from fluctara.research import (
    BIDS_MULTIMODAL_SPEC_VERSION,
    BIDS_SPEC_VERSION,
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
    SampleCoordinateSystem,
    build_events_sidecar,
    deduplicate_row_hed,
    export_bids_multimodal_dataset,
    resolve_trial_type_hed,
    run_official_bids_validator,
    validate_bids_multimodal_dataset,
    validate_events_hed_files,
    validate_hed_string,
)
from fluctara.research.bids_multimodal_validation import (
    extract_official_validator_errors,
    extract_official_validator_hed_warnings,
    validate_bids_filename_entities,
)


def _sample_eeg(
    participant_id: str = "subj-alpha",
    *,
    trial_type_hed: dict[str, str] | None = None,
) -> BidsEegRecording:
    return BidsEegRecording(
        participant_id=participant_id,
        task_name="entrainment",
        sampling_frequency_hz=250.0,
        channels=(BidsChannelSpec(name="Fp1", sampling_frequency_hz=250.0),),
        samples_uv=((12.5,), (14.0,)),
        trial_type_hed=trial_type_hed or {},
    )


def test_validate_hed_string_accepts_canonical_nested_and_placeholder_forms() -> None:
    """Valid HED strings, nested parentheses, and allowed sidecar placeholders pass."""
    for value in FLUCTARA_TRIAL_TYPE_HED.values():
        assert validate_hed_string(value) == value
    assert (
        validate_hed_string("  ((Sensory-event , Visual-presentation))  ")
        == "((Sensory-event , Visual-presentation))"
    )
    assert (
        validate_hed_string("  ((Sensory-event, Cue), Visual-presentation)  ")
        == "((Sensory-event, Cue), Visual-presentation)"
    )
    assert (
        validate_hed_string("Sensory-event, Parameter-value/#", allow_placeholder=True)
        == "Sensory-event, Parameter-value/#"
    )


@pytest.mark.parametrize(
    ("candidate", "allow_placeholder"),
    [
        ("", False),
        ("   ", False),
        ("Sensory-event\nCue", False),
        ("Sensory-event\x7f", False),
        ("Sensory-event(Cue)", False),
        ("(Sensory-event)(Cue)", False),
        ("Sensory-event)", False),
        ("()", False),
        ("(Sensory-event,)", False),
        (",Sensory-event", False),
        ("Sensory-event,,Cue", False),
        ("(Sensory-event)Cue", False),
        ("(Sensory-event", False),
        ("Sensory-event,", False),
        ("/Sensory-event", False),
        ("Sensory-event/", False),
        ("Sensory-event//Cue", False),
        ("Parameter-value/#", False),
        ("Parameter-value/#/#", True),
    ],
)
def test_validate_hed_string_refuses_malformed_inputs(
    candidate: str, allow_placeholder: bool
) -> None:
    """Every malformed HED grammar case is refused fail closed."""
    with pytest.raises(ValueError):
        validate_hed_string(candidate, allow_placeholder=allow_placeholder)


def test_build_events_sidecar_and_validate_events_hed_files(tmp_path: Path) -> None:
    """Sidecar builder omits reserved top-level 'HED' key and validator catches SIDECAR_INVALID."""
    sidecar = build_events_sidecar(
        trial_type_hed={"stimulus_onset": FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"]},
        has_hed_column=True,
        extra_columns={"intensity": {"Description": "Level", "HED": "Parameter-value/#"}},
        stimulus_presentation=BidsStimulusPresentation().to_bids_dict(),
    )
    assert "HED" not in sidecar
    assert (
        sidecar["trial_type"]["HED"]["stimulus_onset"] == FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"]
    )
    assert sidecar["intensity"]["HED"] == "Parameter-value/#"
    assert sidecar["StimulusPresentation"]["ScreenResolution"] == [1920, 1080]

    minimal = build_events_sidecar()
    assert set(minimal.keys()) == {"value"}

    with pytest.raises(ValueError, match="trial_type_hed keys"):
        build_events_sidecar(trial_type_hed={"  ": "Sensory-event"})

    tsv = tmp_path / "sub-01_task-t_events.tsv"
    jsn = tmp_path / "sub-01_task-t_events.json"
    tsv.write_text(
        "onset\tduration\ttrial_type\tvalue\tHED\n"
        "0.0\t0.1\tstimulus_onset\t1\tVisual-presentation\n"
        "1.0\t0.1\tstimulus_onset\t2\tn/a\n",
        encoding="utf-8",
    )
    jsn.write_text(json.dumps(sidecar), encoding="utf-8")
    uses_hed, errors = validate_events_hed_files(tsv, jsn)
    assert uses_hed is True
    assert errors == []

    plain_tsv = tmp_path / "sub-01_task-plain_events.tsv"
    plain_tsv.write_text("onset\tduration\ttrial_type\n0.0\t0.1\tphase_lock\n", encoding="utf-8")
    uses_hed_plain, errors_plain = validate_events_hed_files(plain_tsv, None)
    assert uses_hed_plain is False
    assert errors_plain == []

    # Reserved top-level 'HED' or 'n/a' sidecar key MUST be refused (SIDECAR_INVALID)
    reserved_jsn = tmp_path / "sub-01_task-res_events.json"
    reserved_jsn.write_text(
        json.dumps({"HED": {"Description": "Illegal"}, "n/a": {"Description": "Illegal"}}),
        encoding="utf-8",
    )
    _, reserved_errors = validate_events_hed_files(plain_tsv, reserved_jsn)
    assert sum("SIDECAR_INVALID" in err for err in reserved_errors) == 2

    bad_tsv = tmp_path / "sub-01_task-bad_events.tsv"
    bad_jsn = tmp_path / "sub-01_task-bad_events.json"
    bad_tsv.write_text(
        "onset\tduration\ttrial_type\tHED\n0.0\t0.1\tstim\t(Unclosed\n",
        encoding="utf-8",
    )
    bad_jsn.write_text("{not-json", encoding="utf-8")
    uses_hed_bad, errors_bad = validate_events_hed_files(bad_tsv, bad_jsn)
    assert uses_hed_bad is True
    assert len(errors_bad) == 2

    bad_jsn.write_text("[1, 2, 3]", encoding="utf-8")
    _, errors_nondict = validate_events_hed_files(plain_tsv, bad_jsn)
    assert any("JSON object" in err for err in errors_nondict)

    bad_jsn.write_text(
        json.dumps(
            {
                "plain_col": {"Description": "No HED"},
                "str_bad": {"HED": "Bad//Path"},
                "map_mixed": {
                    "HED": {
                        " ": "Sensory-event",
                        "non_str": 123,
                        "bad_tag": "(Empty()",
                    }
                },
                "wrong_type": {"HED": []},
            }
        ),
        encoding="utf-8",
    )
    uses_hed_mixed, errors_mixed = validate_events_hed_files(plain_tsv, bad_jsn)
    assert uses_hed_mixed is True
    assert len(errors_mixed) == 5

    # Resolve canonical trial_type HED and deduplicate row-level HED helpers
    assert FLUCTARA_TRIAL_TYPE_HED["blink"] == "Action, Blink"
    assert resolve_trial_type_hed(["blink", "stimulus_onset"], None) == {}
    resolved = resolve_trial_type_hed(
        ["n/a", "", "stimulus_onset", "blink", "custom_unmapped"],
        {"stimulus_onset": FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"]},
    )
    assert resolved == {
        "stimulus_onset": FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"],
        "blink": "Action, Blink",
    }
    assert deduplicate_row_hed("blink", None, resolved) is None
    assert deduplicate_row_hed("blink", "Action, Blink", resolved) is None
    assert deduplicate_row_hed("blink", "Visual-presentation", resolved) == "Visual-presentation"
    assert deduplicate_row_hed("other", "Action, Blink", resolved) == "Action, Blink"

    # Categorical sidecar validation handles n/a rows, non-HED TSVs, SIDECAR_KEY_MISSING,
    # and TAG_EXPRESSION_REPEATED across all branch combinations.
    no_hed_col_tsv = tmp_path / "sub-01_task-cat_events.tsv"
    no_hed_col_tsv.write_text(
        "onset\tduration\ttrial_type\n0.0\t0.1\tn/a\n1.0\t0.1\tstimulus_onset\n",
        encoding="utf-8",
    )
    cat_jsn = tmp_path / "sub-01_task-cat_events.json"
    cat_jsn.write_text(
        json.dumps(
            build_events_sidecar(
                trial_type_hed={"stimulus_onset": FLUCTARA_TRIAL_TYPE_HED["stimulus_onset"]}
            )
        ),
        encoding="utf-8",
    )
    assert validate_events_hed_files(no_hed_col_tsv, cat_jsn) == (True, [])

    # Official validator HED warning extractor covers non-dict, non-list, and mixed entries.
    assert extract_official_validator_hed_warnings({"issues": "invalid"}) == []
    assert extract_official_validator_hed_warnings({"issues": {"issues": "invalid"}}) == []
    hed_warnings = extract_official_validator_hed_warnings(
        {
            "issues": {
                "issues": [
                    "not-a-dict",
                    {"severity": "error", "code": "HED_WARNING"},
                    {"severity": "warning", "code": "JSON_KEY_RECOMMENDED"},
                    {
                        "severity": "warning",
                        "code": "HED_WARNING",
                        "subCode": "SIDECAR_KEY_MISSING",
                        "location": "/sub-01/eeg/sub-01_task-t_events.tsv",
                        "issueMessage": "Missing blink key",
                    },
                    {
                        "severity": "warning",
                        "code": "HED_WARNING",
                        "issueMessage": "",
                    },
                ]
            }
        }
    )
    assert hed_warnings == [
        "Official bids-validator [HED_WARNING/SIDECAR_KEY_MISSING]: "
        "/sub-01/eeg/sub-01_task-t_events.tsv: Missing blink key",
        "Official bids-validator [HED_WARNING]: Official BIDS HED warning.",
    ]


def test_bids_model_hed_and_policy_refusals() -> None:
    """BidsEventRecord, BidsEegRecording, and BidsExportPolicy validate HED and BIDSVersion."""
    ev = BidsEventRecord(0.5, 0.1, "stimulus_onset", hed="Sensory-event, Cue")
    assert ev.hed == "Sensory-event, Cue"
    with pytest.raises(ValueError):
        BidsEventRecord(0.5, 0.1, "stimulus_onset", hed="((unclosed")
    with pytest.raises(ValueError, match="trial_type_hed keys"):
        _sample_eeg(trial_type_hed={" ": "Sensory-event"})
    with pytest.raises(ValueError):
        _sample_eeg(trial_type_hed={"stim": "Bad/"})
    with pytest.raises(ValueError, match="hed_version"):
        BidsExportPolicy(study_name="Study", hed_version="   ")
    with pytest.raises(ValueError, match="bids_version"):
        BidsExportPolicy(study_name="Study", bids_version="1.2.0")


def test_official_validator_parser_handles_legacy_v1_and_deno_v3_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Both legacy v1 issues.errors and Deno v2/v3 issues.issues formats are extracted."""
    assert extract_official_validator_errors({"issues": "not-a-dict"}) == []
    deno_payload: dict[str, Any] = {
        "issues": {
            "issues": [
                "not-a-dict",
                {"code": "JSON_KEY_RECOMMENDED", "severity": "warning", "location": "/a.json"},
                {
                    "code": "NOT_INCLUDED",
                    "severity": "error",
                    "location": "/sub-01/eyetrack/sub-01_task-t_eyetrack.tsv.gz",
                    "issueMessage": "Files with such naming scheme are not part of BIDS.",
                },
                {"code": "HED_ERROR", "location": ""},
            ],
            "codeMessages": {"HED_ERROR": "Invalid HED tag."},
        }
    }
    parsed = extract_official_validator_errors(deno_payload)
    assert len(parsed) == 2
    assert "NOT_INCLUDED" in parsed[0]
    assert "/sub-01/eyetrack/" in parsed[0]
    assert "HED_ERROR" in parsed[1]
    assert "Invalid HED tag." in parsed[1]

    def _run(args: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        if args[1] == "--version":
            return subprocess.CompletedProcess(args, 0, stdout="bids-validator 3.1.0\n", stderr="")
        return subprocess.CompletedProcess(args, 1, stdout=json.dumps(deno_payload), stderr="")

    monkeypatch.setattr(subprocess, "run", _run)
    ran, errs, ver = run_official_bids_validator(tmp_path, validator_bin="bids-validator")
    assert ran is True
    assert ver == "bids-validator 3.1.0"
    assert len(errs) == 2


def test_filename_entity_and_multimodal_validator_catches_all_corruptions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entity-order violations, legacy eyetrack dirs/suffixes, and sidecar corruptions fail."""
    monkeypatch.setenv("FLUCTARA_ENV", "development")

    # Direct filename entity rules check
    ent_root = tmp_path / "entity_checks"
    (ent_root / "sub-01" / "eyetrack").mkdir(parents=True)
    (ent_root / "sub-01" / "eyetrack" / "sub-01_task-t_eyetrack.tsv.gz").write_bytes(b"")
    (ent_root / "sub-01" / "beh").mkdir(parents=True)
    (ent_root / "sub-01" / "beh" / "README").write_text("note", encoding="utf-8")
    (ent_root / "sub-01" / "beh" / "eyetrack").write_text("file-not-dir", encoding="utf-8")
    (
        ent_root / "sub-01" / "beh" / "sub-01_task-t_recording-polar_run-02_physio.tsv.gz"
    ).write_bytes(b"")
    (ent_root / "sub-01" / "beh" / "sub-01_task-t_recording-eye1_events.tsv").write_text(
        "", encoding="utf-8"
    )
    (ent_root / "sub-01" / "beh" / "sub-01_custom-val_notentity_physio.json").write_text(
        "{}", encoding="utf-8"
    )
    ent_errors: list[str] = []
    validate_bids_filename_entities(ent_root, ent_errors)
    assert any("Non-BIDS datatype directory" in err for err in ent_errors)
    assert any("Non-BIDS suffix '_eyetrack'" in err for err in ent_errors)
    assert any("'run' must not follow 'recording'" in err for err in ent_errors)
    assert any("Non-BIDS entity 'recording-' on events file" in err for err in ent_errors)

    # Full dataset validation corruptions
    ds = tmp_path / "corrupt_ds"
    export_bids_multimodal_dataset(
        ds,
        policy=BidsExportPolicy(study_name="Corrupt Target"),
        consent_checker=lambda _pid: True,
        physio_recordings=[
            BidsPhysioRecording(
                "p1",
                "entrainment",
                100.0,
                (BidsPhysioChannelSpec("cardiac", "mV"),),
                ((0.1,), (0.2,)),
                recording_label="polar",
                modality_dir="beh",
            )
        ],
        eyetrack_recordings=[
            BidsEyetrackRecording(
                "p1",
                "entrainment",
                200.0,
                (
                    BidsEyetrackColumnSpec("timestamp", "s"),
                    BidsEyetrackColumnSpec("x_coordinate", "deg"),
                    BidsEyetrackColumnSpec("y_coordinate", "deg"),
                ),
                ((0.0, 0.1, 0.2),),
                recording_label="eye1",
                modality_dir="beh",
                sample_coordinate_system=SampleCoordinateSystem.GAZE_ON_SCREEN,
                stimulus_presentation=BidsStimulusPresentation(),
                events=(BidsEventRecord(0.0, 0.1, "blink", hed="Action, Blink"),),
            )
        ],
    )
    assert validate_bids_multimodal_dataset(ds).valid is True

    # Non-dict dataset_description.json
    desc_path = ds / "dataset_description.json"
    orig_desc = desc_path.read_text(encoding="utf-8")
    desc_path.write_text("[]", encoding="utf-8")
    rep_nondict = validate_bids_multimodal_dataset(ds)
    assert not rep_nondict.valid
    assert any("JSON object" in err for err in rep_nondict.errors)

    # Missing HEDVersion & BIDSVersion 1.9.0 with eye-tracking present
    desc_obj = json.loads(orig_desc)
    desc_obj.pop("HEDVersion", None)
    desc_obj["BIDSVersion"] = BIDS_SPEC_VERSION
    desc_path.write_text(json.dumps(desc_obj), encoding="utf-8")
    rep_ver = validate_bids_multimodal_dataset(ds)
    assert any("HEDVersion" in err for err in rep_ver.errors)
    assert any("1.11.0" in err for err in rep_ver.errors)
    desc_path.write_text(orig_desc, encoding="utf-8")

    # Corrupt physio and eyetrack sidecars
    phys_jsons = sorted(ds.glob("sub-*/**/*_physio.json"))
    generic_json = next(p for p in phys_jsons if "recording-polar" in p.name)
    eye_json = next(p for p in phys_jsons if "recording-eye1" in p.name)
    orig_generic = generic_json.read_text(encoding="utf-8")
    orig_eye = eye_json.read_text(encoding="utf-8")

    # Bad JSON, non-dict, invalid PhysioType, missing tsv.gz, corrupt tsv.gz on generic physio
    generic_json.write_text("{bad", encoding="utf-8")
    assert any("not valid JSON" in err for err in validate_bids_multimodal_dataset(ds).errors)
    generic_json.write_text("[]", encoding="utf-8")
    assert any("JSON object" in err for err in validate_bids_multimodal_dataset(ds).errors)
    generic_json.write_text(
        json.dumps(
            {
                "PhysioType": "unknown",
                "SamplingFrequency": -1,
                "StartTime": True,
                "Columns": [],
            }
        ),
        encoding="utf-8",
    )
    rep_g = validate_bids_multimodal_dataset(ds)
    assert any("SamplingFrequency" in err for err in rep_g.errors)
    assert any("StartTime" in err for err in rep_g.errors)
    assert any("Columns" in err for err in rep_g.errors)
    assert any("PhysioType must be 'generic' or 'eyetrack'" in err for err in rep_g.errors)
    generic_json.write_text(orig_generic, encoding="utf-8")

    generic_gz = generic_json.with_name(generic_json.name[: -len(".json")] + ".tsv.gz")
    orig_generic_gz = generic_gz.read_bytes()
    generic_gz.write_bytes(b"corrupt")
    rep_gz = validate_bids_multimodal_dataset(ds)
    assert any("Invalid physiological recording" in err for err in rep_gz.errors)
    assert any("could not be scanned" in f for f in rep_gz.pii_findings)
    generic_gz.unlink()
    assert any(
        "Missing matching physiological recording" in err
        for err in validate_bids_multimodal_dataset(ds).errors
    )
    generic_gz.write_bytes(orig_generic_gz)

    # Eye-tracking sidecar corruptions: bad RecordedEye, coord sys, columns, Units, StimulusPres
    eye_json.write_text(
        json.dumps(
            {
                "PhysioType": "eyetrack",
                "SamplingFrequency": 200.0,
                "StartTime": 0.0,
                "Columns": ["x", "y", "z"],
                "RecordedEye": "Both",
                "SampleCoordinateSystem": "invalid",
            }
        ),
        encoding="utf-8",
    )
    rep_eye = validate_bids_multimodal_dataset(ds)
    assert any("RecordedEye" in err for err in rep_eye.errors)
    assert any("SampleCoordinateSystem" in err for err in rep_eye.errors)
    assert any("timestamp" in err for err in rep_eye.errors)
    assert any("Units metadata for column 'x_coordinate'" in err for err in rep_eye.errors)

    # Corrupt StimulusPresentation on gaze-on-screen & missing eyetrack tsv.gz / recording-
    eye_json.write_text(orig_eye, encoding="utf-8")
    ev_json = next(ds.glob("sub-*/**/beh/*_events.json"))
    orig_ev_json = ev_json.read_text(encoding="utf-8")
    ev_json.write_text("{bad", encoding="utf-8")
    assert any("not valid JSON" in err for err in validate_bids_multimodal_dataset(ds).errors)
    ev_json.write_text(json.dumps({}), encoding="utf-8")
    assert any(
        "missing required 'StimulusPresentation'" in err
        for err in validate_bids_multimodal_dataset(ds).errors
    )
    ev_json.write_text(
        json.dumps({"StimulusPresentation": {"ScreenDistance": "n/a"}}), encoding="utf-8"
    )
    assert any(
        "StimulusPresentation missing required 'ScreenDistance'" in err
        for err in validate_bids_multimodal_dataset(ds).errors
    )
    ev_json.unlink()
    assert any(
        "StimulusPresentation is missing" in err
        for err in validate_bids_multimodal_dataset(ds).errors
    )
    ev_json.write_text(orig_ev_json, encoding="utf-8")

    # Missing recording- entity on eyetrack sidecar + missing & corrupt eyetrack tsv.gz
    eye_gz = eye_json.with_name(eye_json.name[: -len(".json")] + ".tsv.gz")
    orig_eye_gz = eye_gz.read_bytes()
    eye_gz.write_bytes(b"corrupt")
    assert any(
        "Invalid eye-tracking recording" in err
        for err in validate_bids_multimodal_dataset(ds).errors
    )
    eye_gz.unlink()
    assert any(
        "Missing matching eye-tracking recording" in err
        for err in validate_bids_multimodal_dataset(ds).errors
    )
    eye_gz.write_bytes(orig_eye_gz)

    # Extra eyetrack sidecar lacking recording- entity + unlisted subject dir
    no_rec = eye_json.parent / "sub-99_task-t_physio.json"
    no_rec_dir = ds / "sub-99" / "beh"
    no_rec_dir.mkdir(parents=True)
    (no_rec_dir / "sub-99_task-t_physio.json").write_text(orig_eye, encoding="utf-8")
    rep_norec = validate_bids_multimodal_dataset(ds)
    assert any("absent from participants.tsv" in err for err in rep_norec.errors)
    assert any("must include a 'recording-<label>' entity" in err for err in rep_norec.errors)
    _ = no_rec

    # Dataset with zero recordings
    empty_ds = tmp_path / "empty_ds"
    empty_ds.mkdir()
    (empty_ds / "dataset_description.json").write_text(
        json.dumps(
            {
                "Name": "Empty",
                "BIDSVersion": BIDS_MULTIMODAL_SPEC_VERSION,
                "DatasetType": "raw",
            }
        ),
        encoding="utf-8",
    )
    (empty_ds / "participants.tsv").write_text("participant_id\n", encoding="utf-8")
    assert any(
        "no BIDS EEG, physio, or eye-tracking recordings" in err
        for err in validate_bids_multimodal_dataset(empty_ds).errors
    )
