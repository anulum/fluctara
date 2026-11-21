# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local sensory-safety veto and claim-policy firewall for portable experiences
"""Enforce sensory-modulation bounds and claim-origin rules before saving or exporting bundles.

An Ed25519 signature on a portable experience archive proves issuer authenticity
and byte integrity, never clinical efficacy or personal sensory safety. Before
an archive is exported or saved into a recipient's Studio workspace, this module
evaluates:

1. **Claim-policy firewall** (:func:`fluctara.claims.policy.validate_initial_claim`):
   binds ``claim_classification`` (``"exploratory"`` or ``"cultural"``) to its
   authorised origin, intended use and stage, and screens user-visible project,
   scene and marker text against unverified clinical, diagnostic or therapeutic
   treatment claims.
2. **Acoustic & visual safety**: verifies carrier frequencies and binaural ear
   tones (``left = carrier``, ``right = carrier + beat``, matching
   :func:`fluctara.studio.export_timeline._rates`) lie in
   ``[20 Hz, min(20 kHz, 0.80 * nyquist)]``, beat and pulse frequencies lie in
   ``(0, 100] Hz``, observed pre-clamp mastering stays within digital-overload
   bounds (``sample_peak <= 2.0`` and ``clipped_samples`` at most ``10 %`` of
   ``frame_count * channels`` under ``normalization="none"``), audiovisual
   frame rate lies in ``[1, 60] fps``, and audiovisual scene-cue transitions on
   ``StudioAudiovisualSettings.video.scenes`` never exceed ``3 Hz`` (six visual
   cuts inside any 1 s window; :mod:`fluctara.visualization.photosensitivity`).
   Audio-only ``scene.volume`` envelopes do not drive video luminance and are
   not screened as visual flashes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fluctara.claims.contracts import ClaimEvidenceStage, ClaimIntendedUse, ClaimOrigin
from fluctara.claims.policy import validate_initial_claim
from fluctara.contracts.ambient_scene import BinauralBody, IsochronicBody
from fluctara.contracts.experience_bundle import (
    BundleClaimClassification,
    ExperienceReceipt,
    ExperienceRights,
)
from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings, VideoSceneCue
from fluctara.contracts.studio_project import PortableStudioDocument, StudioProjectContent
from fluctara.contracts.studio_timeline import TimelineScene
from fluctara.visualization.photosensitivity import (
    FLASH_WINDOW_NS,
    MAXIMUM_FLASH_TRANSITIONS_PER_WINDOW,
    MAXIMUM_GENERAL_FLASH_HZ,
    MINIMUM_QUALIFIED_GAMMA_HZ,
)

MIN_SAFE_CARRIER_HZ = 20.0
MAX_SAFE_CARRIER_HZ = 20_000.0
NYQUIST_HEADROOM_RATIO = 0.80
MAX_SAFE_MODULATION_HZ = 100.0
MAX_SAFE_PRECLAMP_PEAK = 2.0
MAX_CLIPPED_SAMPLE_DENOMINATOR = 10

_UNVERIFIED_CLINICAL_CLAIM_RE = re.compile(
    r"\b("
    r"cures?|cured|curing|"
    r"(?:treats?|treated|treating)\s+"
    r"(?:insomnia|anxiety|depression|pain|tinnitus|adhd|ptsd|migraine|stress|"
    r"seizures?|epilepsy|disease|disorder|illness|symptoms?)|"
    r"diagnos(?:e|es|ed|is|tic)|"
    r"clinically\s+proven|"
    r"(?:medical|therapeutic|seizure)\s+treatment|"
    r"prescribed\s+therapy|"
    r"fda[\s-]+approved|"
    r"antidepressant\s+replacement"
    r")\b",
    re.IGNORECASE,
)


class ExperienceSafetyVetoError(ValueError):
    """Portable experience fails sensory-modulation safety or claim-policy screening."""


@dataclass(frozen=True)
class ExperienceSafetyAssessment:
    """Validated claim classification and sensory-safety clearance for a bundle."""

    claim_classification: BundleClaimClassification
    origin: ClaimOrigin
    intended_use: ClaimIntendedUse
    stage: ClaimEvidenceStage


def resolve_bundle_claim_policy(
    classification: BundleClaimClassification | None,
) -> ExperienceSafetyAssessment:
    """Map ``classification`` onto its canonical :mod:`fluctara.claims.policy` triple.

    Parameters
    ----------
    classification : {'exploratory', 'cultural'} or None
        Declared bundle claim category; ``None`` defaults to ``'exploratory'``
        for backward compatibility with original v1 archives.

    Returns
    -------
    ExperienceSafetyAssessment
        Validated claim origin, intended use and evidence stage.
    """
    effective: BundleClaimClassification = (
        "exploratory" if classification is None else classification
    )
    if effective == "cultural":
        origin = ClaimOrigin.CULTURAL_RECORD
        intended_use = ClaimIntendedUse.CULTURAL_CONTEXT
        stage = ClaimEvidenceStage.CULTURAL
    else:
        origin = ClaimOrigin.EXPERIMENTAL_LAB
        intended_use = ClaimIntendedUse.EXPLORATORY_HYPOTHESIS
        stage = ClaimEvidenceStage.EXPLORATORY
    validate_initial_claim(origin, intended_use, stage)
    return ExperienceSafetyAssessment(
        claim_classification=effective,
        origin=origin,
        intended_use=intended_use,
        stage=stage,
    )


def _screen_unverified_clinical_text(texts: tuple[str, ...]) -> None:
    """Refuse prohibited therapeutic, diagnostic or cure assertions in bundle labels."""
    for item in texts:
        if _UNVERIFIED_CLINICAL_CLAIM_RE.search(item) is not None:
            raise ExperienceSafetyVetoError(
                "Experience bundle text asserts an unverified clinical or therapeutic claim"
            )


def _numeric_param(parameters: Mapping[str, object], key: str) -> float | None:
    """Read an optional numeric generator parameter (``StudioSettings`` rejects bool and NaN)."""
    value = parameters.get(key)
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _screen_audiovisual_cues(
    scenes: Sequence[VideoSceneCue],
    sample_rate_hz: int,
) -> None:
    """Refuse audiovisual scene-cue trains exceeding 6 cuts (> 3 Hz) in any 1 s window.

    Every visual scene transition after the initial frame-zero cue is counted
    (including the first cut) on the exact original audio clock so rapid figure
    switching cannot introduce photoparoxysmal flash trains.
    """
    if len(scenes) <= 1:
        return

    transitions_ns = [
        (cue.start_audio_frame * 1_000_000_000) // sample_rate_hz for cue in scenes[1:]
    ]

    left = 0
    peak_transitions = 0
    for right, timestamp in enumerate(transitions_ns):
        while timestamp - transitions_ns[left] > FLASH_WINDOW_NS:
            left += 1
        peak_transitions = max(peak_transitions, right - left + 1)

    if peak_transitions > MAXIMUM_FLASH_TRANSITIONS_PER_WINDOW:
        estimated_flash_hz = peak_transitions / 2.0
        if estimated_flash_hz < MINIMUM_QUALIFIED_GAMMA_HZ:
            raise ExperienceSafetyVetoError(
                "Audiovisual scene transitions fall in the (3, 30) Hz photoparoxysmal band"
            )
        raise ExperienceSafetyVetoError(
            "High-rate audiovisual scene transitions require calibrated display qualification"
        )


def _screen_timeline_scene(scene: TimelineScene, max_carrier_hz: float) -> None:
    """Validate Nyquist headroom for binaural (left=carrier, right=carrier+beat) and tonal scenes.

    Lower audible bounds (``>= 20 Hz``), modulation bounds (``0.1..100 Hz``) and
    solfeggio upper bounds (``<= 2 000 Hz``, below the ``3 200 Hz`` minimum
    Nyquist headroom at ``8 000 Hz``) are already enforced strictly by
    :mod:`fluctara.contracts.ambient_scene` and :class:`TimelineScene`.
    """
    body = scene.body
    if isinstance(body, BinauralBody):
        if body.carrier_hz > max_carrier_hz:
            raise ExperienceSafetyVetoError("Timeline binaural carrier exceeds safe audible bounds")
        if body.carrier_hz + body.beat_hz > max_carrier_hz:
            raise ExperienceSafetyVetoError(
                "Timeline right-ear binaural tone (carrier + beat) exceeds Nyquist safety headroom"
            )
    elif isinstance(body, IsochronicBody) and body.carrier_hz > max_carrier_hz:
        raise ExperienceSafetyVetoError("Timeline isochronic carrier exceeds safe audible bounds")


def evaluate_imported_experience_safety(
    portable: PortableStudioDocument,
    receipt: ExperienceReceipt,
    rights: ExperienceRights,
) -> ExperienceSafetyAssessment:
    """Screen portable project content, mastering observations and claim classification.

    Parameters
    ----------
    portable : PortableStudioDocument
        Verified portable generator or timeline envelope.
    receipt : ExperienceReceipt
        Verified portable render receipt.
    rights : ExperienceRights
        Verified portable source provenance and optional claim classification.

    Returns
    -------
    ExperienceSafetyAssessment
        Validated claim-policy triple after sensory-modulation checks clear.

    Raises
    ------
    ExperienceSafetyVetoError
        Any clinical claim violation, mastering overload or unsafe sensory modulation.
    """
    assessment = resolve_bundle_claim_policy(rights.claim_classification)

    if (
        receipt.mastering.sample_peak > MAX_SAFE_PRECLAMP_PEAK
        or receipt.mastering.clipped_samples * MAX_CLIPPED_SAMPLE_DENOMINATOR
        > receipt.frame_count * receipt.channels
    ):
        raise ExperienceSafetyVetoError(
            "Experience receipt reports excessive pre-clamp overload or sustained clipping"
        )

    max_carrier_hz = min(
        MAX_SAFE_CARRIER_HZ, NYQUIST_HEADROOM_RATIO * (receipt.sample_rate_hz / 2.0)
    )
    content = portable.content()

    if isinstance(content, StudioProjectContent):
        _screen_unverified_clinical_text((content.title,))
        params: dict[str, object] = dict(content.settings.parameters)
        for carrier_key in ("carrier_hz", "base_freq", "frequency_hz"):
            carrier = _numeric_param(params, carrier_key)
            if carrier is not None and not MIN_SAFE_CARRIER_HZ <= carrier <= max_carrier_hz:
                raise ExperienceSafetyVetoError(
                    "Generator carrier frequency lies outside [20 Hz, 0.80 * Nyquist]"
                )
        for mod_key in ("beat_hz", "pulse_hz"):
            mod_hz = _numeric_param(params, mod_key)
            if mod_hz is not None and not 0.0 < mod_hz <= MAX_SAFE_MODULATION_HZ:
                raise ExperienceSafetyVetoError(
                    "Generator beat or pulse rate lies outside (0, 100] Hz"
                )
        for flash_key in ("flash_hz", "strobe_hz", "visual_hz"):
            flash_hz = _numeric_param(params, flash_key)
            if flash_hz is not None and flash_hz > MAXIMUM_GENERAL_FLASH_HZ:
                raise ExperienceSafetyVetoError(
                    "Portable generator cannot carry above-3 Hz visual flash parameters"
                )
        amplitude = _numeric_param(params, "amplitude")
        if amplitude is not None and not 0.0 < amplitude <= 1.0:
            raise ExperienceSafetyVetoError("Generator amplitude lies outside (0, 1]")
    else:
        labels = (
            content.title,
            *(scene.label for scene in content.scenes),
            *(marker.label for marker in content.markers),
        )
        _screen_unverified_clinical_text(labels)
        for scene in content.scenes:
            _screen_timeline_scene(scene, max_carrier_hz)

    # VideoFrameRate.reduced_rate strictly enforces 1 <= fps <= 60 on receipt construction.
    if isinstance(receipt.settings, StudioAudiovisualSettings):
        _screen_audiovisual_cues(receipt.settings.video.scenes, receipt.sample_rate_hz)

    return assessment
