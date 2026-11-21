# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit qualification for portable experience sensory-safety veto and claim policy
"""Verify claim-origin binding, clinical-text screening and modulation/clipping safety bounds."""

from __future__ import annotations

from typing import Literal

import pytest

from fluctara.claims.contracts import ClaimEvidenceStage, ClaimIntendedUse, ClaimOrigin
from fluctara.contracts.ambient_scene import BinauralBody, IsochronicBody, NoiseBody, SolfeggioBody
from fluctara.contracts.experience_bundle import ExperienceReceipt, ExperienceRights
from fluctara.contracts.studio_audiovisual import (
    StudioAudiovisualSettings,
    StudioVideoSettings,
    VideoFrameRate,
    VideoSceneCue,
)
from fluctara.contracts.studio_project import (
    PortableStudioProject,
    StudioProjectContent,
    StudioSettings,
)
from fluctara.contracts.studio_timeline import (
    PortableStudioTimeline,
    StudioTimelineContent,
    TimelineMarker,
    TimelineScene,
    VolumePoint,
)
from fluctara.studio.experience_safety_veto import (
    ExperienceSafetyVetoError,
    evaluate_imported_experience_safety,
    resolve_bundle_claim_policy,
)


def _receipt_for(
    project_sha256: str,
    *,
    sample_rate_hz: int = 44_100,
    frame_count: int = 44_100,
    sample_peak: float = 0.4,
    clipped_samples: int = 0,
    audiovisual: bool = False,
    video: StudioVideoSettings | None = None,
) -> ExperienceReceipt:
    if video is not None:
        settings: dict[str, object] = StudioAudiovisualSettings(video=video).model_dump(mode="json")
        is_av = True
    elif audiovisual:
        settings = StudioAudiovisualSettings().model_dump(mode="json")
        is_av = True
    else:
        settings = {"format": "wav", "bit_depth": 24, "cycles": 1}
        is_av = False
    return ExperienceReceipt.model_validate(
        dict(
            project_sha256=project_sha256,
            canonical_pcm_sha256="a" * 64,
            sample_rate_hz=sample_rate_hz,
            frame_count=frame_count,
            master_bit_depth=24,
            settings=settings,
            renderer=dict(
                renderer=(
                    "fluctara.studio-audiovisual-renderer.v1"
                    if is_av
                    else "fluctara.studio-audio-renderer.v1"
                ),
                source_sha256="b" * 64,
                dependency_sha256="c" * 64,
                toolchain={"native": "studio-streams.v1"},
            ),
            codec="ffv1-pcm+h264-aac-review-package" if is_av else "pcm_24bit",
            mastering=dict(sample_peak=sample_peak, clipped_samples=clipped_samples),
        )
    )


def _single_scene_timeline(
    body: BinauralBody | IsochronicBody | SolfeggioBody | NoiseBody,
    *,
    sample_rate_hz: Literal[44100] = 44_100,
) -> PortableStudioTimeline:
    return PortableStudioTimeline.from_content(
        StudioTimelineContent(
            title="Boundary study",
            sample_rate_hz=sample_rate_hz,
            master_volume=0.8,
            loop=False,
            scenes=[
                TimelineScene(
                    id="s1",
                    label="Scene",
                    duration_frames=sample_rate_hz,
                    transition_frames=sample_rate_hz // 20,
                    transition_curve="linear",
                    body=body,
                    muted=False,
                    solo=False,
                    volume=[VolumePoint(frame=0, value=1.0, rule="step")],
                )
            ],
            markers=[],
        )
    )


def test_resolve_bundle_claim_policy_exploratory_and_cultural() -> None:
    """Default unset v1 archives to exploratory and bind cultural records to cultural context."""
    default_assessment = resolve_bundle_claim_policy(None)
    assert default_assessment.claim_classification == "exploratory"
    assert default_assessment.origin is ClaimOrigin.EXPERIMENTAL_LAB
    assert default_assessment.intended_use is ClaimIntendedUse.EXPLORATORY_HYPOTHESIS
    assert default_assessment.stage is ClaimEvidenceStage.EXPLORATORY

    cultural = resolve_bundle_claim_policy("cultural")
    assert cultural.claim_classification == "cultural"
    assert cultural.origin is ClaimOrigin.CULTURAL_RECORD
    assert cultural.intended_use is ClaimIntendedUse.CULTURAL_CONTEXT
    assert cultural.stage is ClaimEvidenceStage.CULTURAL


def test_generator_non_numeric_and_missing_parameters_pass_public_safety_gate() -> None:
    """Non-numeric strings, coordinate vectors and absent optional keys pass public screening."""
    project = PortableStudioProject.from_content(
        StudioProjectContent(
            title="Chaos noise texture study",
            settings=StudioSettings(
                generator="chaos",
                parameters={
                    "duration_s": 1.0,
                    "sample_rate": 44_100,
                    "carrier_hz": "auto",
                    "color": "pink",
                    "initial_state": (0.1, 0.2, 0.3),
                },
            ),
        )
    )
    rights = ExperienceRights(projection="private", claim_classification="exploratory")
    assessment = evaluate_imported_experience_safety(project, _receipt_for(project.sha256), rights)
    assert assessment.claim_classification == "exploratory"


def test_generator_bundle_safety_passes_valid_and_vetoes_unsafe_claims_or_rates() -> None:
    """Screen v1 generator projects for clinical text, clipping, carrier, beat, flash and peak."""
    safe_project = PortableStudioProject.from_content(
        StudioProjectContent(
            title="432 Hz contemplative fifth study",
            settings=StudioSettings(
                generator="binaural",
                parameters={
                    "duration_s": 1.0,
                    "sample_rate": 44_100,
                    "carrier_hz": 432.0,
                    "beat_hz": 8.0,
                    "amplitude": 0.5,
                    "flash_hz": 2.0,
                },
            ),
        )
    )
    receipt = _receipt_for(safe_project.sha256, audiovisual=True)
    rights = ExperienceRights(projection="private", claim_classification="cultural")
    result = evaluate_imported_experience_safety(safe_project, receipt, rights)
    assert result.claim_classification == "cultural"

    # Bounded transient pre-clamp peaks (e.g. default binaural/chaos at 1.26, < 10% clipped) pass:
    bounded = evaluate_imported_experience_safety(
        safe_project,
        _receipt_for(safe_project.sha256, sample_peak=1.26, clipped_samples=400),
        rights,
    )
    assert bounded.claim_classification == "cultural"

    # Sustained clipping (> 10% of 88200 samples) or > 2.0 pre-clamp overload vetoed:
    with pytest.raises(ExperienceSafetyVetoError, match="sustained clipping"):
        evaluate_imported_experience_safety(
            safe_project, _receipt_for(safe_project.sha256, clipped_samples=8_821), rights
        )
    with pytest.raises(ExperienceSafetyVetoError, match="pre-clamp overload"):
        evaluate_imported_experience_safety(
            safe_project, _receipt_for(safe_project.sha256, sample_peak=2.05), rights
        )

    # Harmless everyday words such as "Weekend treats" pass clinical screening:
    benign_project = PortableStudioProject.from_content(
        StudioProjectContent(
            title="Weekend treats soundscape",
            settings=StudioSettings(
                generator="binaural", parameters={"duration_s": 1.0, "sample_rate": 44_100}
            ),
        )
    )
    assert (
        evaluate_imported_experience_safety(
            benign_project, _receipt_for(benign_project.sha256), rights
        ).claim_classification
        == "cultural"
    )

    # Prohibited clinical cure/treatment claim in title vetoed:
    for bad_title in (
        "Clinically proven medical treatment that cures insomnia",
        "Protocol that treats anxiety and tinnitus",
    ):
        clinical_project = PortableStudioProject.from_content(
            StudioProjectContent(
                title=bad_title,
                settings=StudioSettings(
                    generator="binaural", parameters={"duration_s": 1.0, "sample_rate": 44_100}
                ),
            )
        )
        with pytest.raises(ExperienceSafetyVetoError, match="unverified clinical"):
            evaluate_imported_experience_safety(
                clinical_project, _receipt_for(clinical_project.sha256), rights
            )

    # Out-of-band carrier (< 20 Hz or > 0.80 * Nyquist), beat, flash and amplitude:
    for bad_params, pattern in (
        ({"duration_s": 1.0, "sample_rate": 44_100, "carrier_hz": 12.0}, "carrier frequency"),
        ({"duration_s": 1.0, "sample_rate": 44_100, "base_freq": 19_000.0}, "carrier frequency"),
        ({"duration_s": 1.0, "sample_rate": 44_100, "beat_hz": 140.0}, "beat or pulse"),
        ({"duration_s": 1.0, "sample_rate": 44_100, "flash_hz": 20.0}, "visual flash"),
        ({"duration_s": 1.0, "sample_rate": 44_100, "amplitude": 1.5}, "amplitude"),
    ):
        params: dict[str, int | float | str | tuple[int | float, int | float, int | float]] = dict(
            bad_params
        )
        bad_proj = PortableStudioProject.from_content(
            StudioProjectContent(
                title="Exploratory study",
                settings=StudioSettings(generator="binaural", parameters=params),
            )
        )
        with pytest.raises(ExperienceSafetyVetoError, match=pattern):
            evaluate_imported_experience_safety(bad_proj, _receipt_for(bad_proj.sha256), rights)


def test_timeline_safety_passes_valid_scenes_and_vetoes_photoparoxysmal_cues() -> None:
    """Screen v2 timelines across all scene bodies and audiovisual cue trains via public API."""
    sr: Literal[44100] = 44_100
    safe_timeline = PortableStudioTimeline.from_content(
        StudioTimelineContent(
            title="Contemplative multi-scene study",
            sample_rate_hz=sr,
            master_volume=0.8,
            loop=False,
            scenes=[
                TimelineScene(
                    id="s1",
                    label="Warmup binaural",
                    duration_frames=sr,
                    transition_frames=sr // 20,
                    transition_curve="raised-cosine",
                    body=BinauralBody(
                        type="binaural", carrier_hz=220.0, beat_hz=10.0, amplitude=0.4
                    ),
                    muted=False,
                    solo=False,
                    volume=[
                        VolumePoint(frame=0, value=0.2, rule="step"),
                        VolumePoint(frame=sr // 2, value=0.8, rule="linear"),
                        VolumePoint(frame=sr - 1, value=0.7, rule="step"),
                    ],
                ),
                TimelineScene(
                    id="s2",
                    label="Isochronic focus",
                    duration_frames=sr,
                    transition_frames=sr // 20,
                    transition_curve="linear",
                    body=IsochronicBody(
                        type="isochronic",
                        carrier_hz=250.0,
                        pulse_hz=12.0,
                        amplitude=0.4,
                        duty_cycle=0.5,
                    ),
                    muted=False,
                    solo=False,
                    volume=[VolumePoint(frame=0, value=1.0, rule="step")],
                ),
                TimelineScene(
                    id="s3",
                    label="Solfeggio tone",
                    duration_frames=sr,
                    transition_frames=sr // 20,
                    transition_curve="linear",
                    body=SolfeggioBody(type="solfeggio", frequency_hz=528.0, amplitude=0.3),
                    muted=False,
                    solo=False,
                    volume=[VolumePoint(frame=0, value=1.0, rule="step")],
                ),
                TimelineScene(
                    id="s4",
                    label="Pink bed",
                    duration_frames=sr,
                    transition_frames=sr // 20,
                    transition_curve="hold",
                    body=NoiseBody(type="noise", color="pink", amplitude=0.2),
                    muted=False,
                    solo=False,
                    volume=[VolumePoint(frame=0, value=1.0, rule="step")],
                ),
            ],
            markers=[TimelineMarker(id="m1", frame=sr, label="Midpoint observation")],
        )
    )
    receipt = _receipt_for(safe_timeline.sha256, frame_count=sr * 4)
    rights = ExperienceRights(projection="private", claim_classification="exploratory")
    assert (
        evaluate_imported_experience_safety(safe_timeline, receipt, rights).claim_classification
        == "exploratory"
    )

    # Audio-only 10 Hz step volume gating (isochronic-style) is NOT screened as visual flash:
    ten_hz_audio_points = [
        VolumePoint(
            frame=index * (sr // 20),
            value=1.0 if index % 2 == 0 else 0.0,
            rule="step",
        )
        for index in range(22)
    ]
    audio_gated_timeline = PortableStudioTimeline.from_content(
        StudioTimelineContent(
            title="Isochronic audio envelope",
            sample_rate_hz=sr,
            master_volume=0.8,
            loop=False,
            scenes=[
                TimelineScene(
                    id="s1",
                    label="Audio envelope",
                    duration_frames=sr * 2,
                    transition_frames=sr // 20,
                    transition_curve="hold",
                    body=NoiseBody(type="noise", color="white", amplitude=0.5),
                    muted=False,
                    solo=False,
                    volume=ten_hz_audio_points,
                )
            ],
            markers=[],
        )
    )
    assert (
        evaluate_imported_experience_safety(
            audio_gated_timeline,
            _receipt_for(audio_gated_timeline.sha256, frame_count=sr * 2),
            rights,
        ).claim_classification
        == "exploratory"
    )

    # Audiovisual scene-cue screening through public evaluate_imported_experience_safety:
    # 6 cuts inside 1 s (7 cues) == 3.0 Hz passes; 10 cues spread over 3 s passes;
    # 7 cuts inside 1 s (8 cues == 3.5 Hz) refuses in the (3, 30) Hz photoparoxysmal band;
    # 61 cuts inside 1 s at 60 fps (62 cues == 30.5 Hz) requires calibrated display qualification.
    six_cuts = StudioVideoSettings(
        scenes=[
            VideoSceneCue(start_audio_frame=index * (sr // 7), figure="spiral-right", seed=index)
            for index in range(7)
        ]
    )
    assert (
        evaluate_imported_experience_safety(
            safe_timeline,
            _receipt_for(safe_timeline.sha256, frame_count=sr * 4, video=six_cuts),
            rights,
        ).claim_classification
        == "exploratory"
    )

    spread_cuts = StudioVideoSettings(
        scenes=[
            VideoSceneCue(start_audio_frame=index * (sr // 3), figure="spiral-right", seed=index)
            for index in range(10)
        ]
    )
    assert (
        evaluate_imported_experience_safety(
            safe_timeline,
            _receipt_for(safe_timeline.sha256, frame_count=sr * 4, video=spread_cuts),
            rights,
        ).claim_classification
        == "exploratory"
    )

    seven_cuts_in_1s = StudioVideoSettings(
        scenes=[
            VideoSceneCue(start_audio_frame=index * (sr // 8), figure="spiral-right", seed=index)
            for index in range(8)
        ]
    )
    with pytest.raises(ExperienceSafetyVetoError, match="photoparoxysmal"):
        evaluate_imported_experience_safety(
            safe_timeline,
            _receipt_for(safe_timeline.sha256, frame_count=sr * 4, video=seven_cuts_in_1s),
            rights,
        )

    gamma_cues = StudioVideoSettings(
        frame_rate=VideoFrameRate(numerator=60, denominator=1),
        scenes=[
            VideoSceneCue(start_audio_frame=index * 735, figure="spiral-right", seed=index)
            for index in range(62)
        ],
    )
    with pytest.raises(ExperienceSafetyVetoError, match="calibrated display"):
        evaluate_imported_experience_safety(
            safe_timeline,
            _receipt_for(safe_timeline.sha256, frame_count=sr * 4, video=gamma_cues),
            rights,
        )


def test_timeline_nyquist_and_binaural_boundaries_through_public_gate() -> None:
    """Exercise binaural left=carrier / right=carrier+beat and tonal Nyquist limits publicly."""
    rights = ExperienceRights(projection="private", claim_classification="exploratory")
    # At 44.1 kHz, 0.80 * Nyquist = 17,640 Hz.
    # Low pair (20.5 Hz / 22.5 Hz) and exact right-ear headroom (17,600 + 40 = 17,640 Hz) pass:
    for ok_body in (
        BinauralBody(type="binaural", carrier_hz=20.5, beat_hz=2.0, amplitude=0.3),
        BinauralBody(type="binaural", carrier_hz=17_600.0, beat_hz=40.0, amplitude=0.3),
    ):
        timeline = _single_scene_timeline(ok_body)
        assert (
            evaluate_imported_experience_safety(
                timeline, _receipt_for(timeline.sha256), rights
            ).claim_classification
            == "exploratory"
        )

    # 17,600 + 80 = 17,680 Hz exceeds 17,640 Hz (even though symmetric carrier + beat/2 = 17,640):
    for bad_body, pattern in (
        (
            BinauralBody(type="binaural", carrier_hz=17_600.0, beat_hz=80.0, amplitude=0.3),
            "right-ear binaural tone",
        ),
        (
            BinauralBody(type="binaural", carrier_hz=18_000.0, beat_hz=10.0, amplitude=0.3),
            "binaural carrier",
        ),
        (
            IsochronicBody(
                type="isochronic", carrier_hz=18_000.0, pulse_hz=10.0, amplitude=0.3, duty_cycle=0.5
            ),
            "isochronic carrier",
        ),
    ):
        timeline = _single_scene_timeline(bad_body)
        with pytest.raises(ExperienceSafetyVetoError, match=pattern):
            evaluate_imported_experience_safety(timeline, _receipt_for(timeline.sha256), rights)
