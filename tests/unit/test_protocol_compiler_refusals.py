# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every admission refusal of the deterministic protocol compiler
"""Each admission rule of the protocol compiler refuses one realistic mutation.

The qualification claim must verify, be active for the package and cover its exact
tuple, sites, actuators and measures; the capability descriptor must be the present,
known device the package targets, with an actuator channel of the right modality,
site and output qualification for every binding; visual output must use one
luminance unit. Every case goes through ``compile_protocol_package``.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from fluctara.contracts.protocol_package import (
    LegacyProtocolPackageV0,
    migrate_protocol_package_v0,
)
from fluctara.contracts.qualification import (
    QualificationClaim,
    QualificationStatus,
    qualification_claim_digest,
)
from fluctara.protocol_compiler import ProtocolCompilationError, compile_protocol_package
from tests.unit.test_protocol_compiler import _compile_visual_segments, _request
from tests.unit.test_protocol_compiler import examples as examples


def _claim(examples: dict[str, Any], **changes: Any) -> QualificationClaim:
    """Return the fixture claim with ``changes`` applied and its digest recomputed."""
    payload = deepcopy(examples["qualification"])
    target = changes.pop("target", None)
    if target is not None:
        payload["target"] = {**payload["target"], **target}
    payload.update(changes)
    claim = QualificationClaim.model_validate(payload)
    digest = qualification_claim_digest(
        qualification_id=claim.qualification_id,
        version=claim.version,
        target=claim.target,
        status=claim.status,
        evidence=claim.evidence,
        limitations=claim.limitations,
        expires_at=claim.expires_at,
        created_at=claim.created_at,
        operator_id=claim.operator_id,
        previous_claim_sha256=claim.previous_claim_sha256,
    )
    return QualificationClaim.model_validate({**payload, "claim_sha256": digest})


def test_a_claim_whose_digest_does_not_verify_is_refused(examples: dict[str, Any]) -> None:
    """A tampered claim or post-validation package-rule drift fails closed before IR emission."""
    tampered = {**deepcopy(examples["qualification"]), "operator_id": "operator.other"}
    with pytest.raises(ProtocolCompilationError, match="qualification claim hash is invalid"):
        compile_protocol_package(_request(examples, qualification=tampered))

    base_req = _request(
        examples,
        proposals=[{"adaptation_id": "audio.pressure.target", "value": 0.03, "source": "operator"}],
    )
    rule = base_req.package.allowed_adaptations[0]

    missing_seg_pkg = base_req.package.model_copy(
        update={"allowed_adaptations": (rule.model_copy(update={"segment_id": "seg-absent"}),)}
    )
    with pytest.raises(ProtocolCompilationError, match="package adaptation target is missing"):
        compile_protocol_package(base_req.model_copy(update={"package": missing_seg_pkg}))

    unit_drift_pkg = base_req.package.model_copy(
        update={"allowed_adaptations": (rule.model_copy(update={"unit_ucum": "dB"}),)}
    )
    with pytest.raises(
        ProtocolCompilationError, match="proposal target no longer matches package rule"
    ):
        compile_protocol_package(base_req.model_copy(update={"package": unit_drift_pkg}))

    widened_pkg = base_req.package.model_copy(
        update={"allowed_adaptations": (rule.model_copy(update={"maximum": 0.5}),)}
    )
    over_limit_proposal = (base_req.proposals[0].model_copy(update={"value": 0.2}),)
    with pytest.raises(ProtocolCompilationError, match="compiled IR violates package constraints"):
        compile_protocol_package(
            base_req.model_copy(update={"package": widened_pkg, "proposals": over_limit_proposal})
        )


def test_a_limited_claim_admits_only_a_package_that_allows_limited(
    examples: dict[str, Any],
) -> None:
    """A limited qualification is refused unless the package accepts limited qualification."""
    limited = _claim(
        examples, status=QualificationStatus.LIMITED.value, limitations=["indoor only"]
    )
    with pytest.raises(
        ProtocolCompilationError, match="qualification is not active for this package"
    ):
        compile_protocol_package(_request(examples, qualification=limited))
    legacy = deepcopy(examples["legacy_v0"])
    legacy["compatibility"]["allow_limited_qualification"] = True
    accepting = migrate_protocol_package_v0(LegacyProtocolPackageV0.model_validate(legacy))
    result = compile_protocol_package(_request(examples, package=accepting, qualification=limited))
    assert result.package_sha256 == accepting.package_sha256


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ({"firmware_version": "9.9.9"}, "qualification tuple is incompatible with the package"),
        ({"protocol_version": "2.0.0"}, "qualification tuple is incompatible with the package"),
        ({"site_ids": ["left_wrist"]}, "does not cover package sites and actuators"),
        ({"actuator_ids": ["speaker"]}, "does not cover package sites and actuators"),
        ({"measure_ids": ["measure.eda"]}, "does not cover package measures"),
    ],
)
def test_a_claim_must_cover_the_exact_package_tuple(
    examples: dict[str, Any], target: dict[str, Any], message: str
) -> None:
    """Another firmware or protocol version, site, actuator or measure is refused."""
    claim = _claim(examples, target=target)
    with pytest.raises(ProtocolCompilationError, match=message):
        compile_protocol_package(_request(examples, qualification=claim))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {
                "identity": {"unknown_device": True},
                "channel": {"qualification_state": "unqualified_output"},
            },
            "unknown devices cannot compile live output",
        ),
        (
            {"descriptor_id": "device.audio.2"},
            "capability device does not match compatibility target",
        ),
        ({"identity": {"firmware_version": "1.2.4"}}, "capability firmware does not match"),
        ({"identity": {"application_version": "0.3.0"}}, "capability application does not match"),
        ({"channel": {"channel_id": "audio.other"}}, "required capability channel is unavailable"),
        (
            {"channel": {"role": "sensor", "qualification_state": "passive_read_only"}},
            "live IR requires an actuator capability",
        ),
        ({"channel": {"modality_id": "visual_display"}}, "capability modality does not match IR"),
        ({"channel": {"site_ids": ["left_wrist"]}}, "capability site does not cover IR placement"),
        (
            {"channel": {"qualification_state": "unqualified_output"}},
            "capability channel is not qualified for output",
        ),
    ],
)
def test_the_capability_must_be_the_targeted_device_and_channel(
    examples: dict[str, Any], change: dict[str, Any], message: str
) -> None:
    """Each capability admission rule refuses one change of the fixture descriptor."""
    capability = deepcopy(examples["capability"])
    if "identity" in change:
        capability["identity"].update(change["identity"])
    if "channel" in change:
        capability["channels"][0].update(change["channel"])
    if "descriptor_id" in change:
        capability["descriptor_id"] = change["descriptor_id"]
        capability["identity"]["runtime_device_id"] = change["descriptor_id"]
    with pytest.raises(ProtocolCompilationError, match=message):
        compile_protocol_package(_request(examples, capability=capability))


def test_visual_output_must_keep_one_luminance_unit(examples: dict[str, Any]) -> None:
    """Segments that mix absolute and relative luminance are refused."""
    limit = {
        "limit_id": "visual-luminance",
        "certainty": "qualified_device_profile",
        "policy_ref_id": "safety-v1",
        "source_refs": ["SRC-ITU-H870"],
        "minimum": 0.0,
    }
    limits = [
        {**limit, "quantity_id": "luminance", "unit_ucum": "cd/m2", "maximum": 100.0},
        {
            **limit,
            "limit_id": "visual-relative",
            "quantity_id": "relative_luminance",
            "unit_ucum": "1",
            "maximum": 1.0,
        },
    ]
    with pytest.raises(ProtocolCompilationError, match="mixes incompatible luminance units"):
        _compile_visual_segments(
            examples,
            [
                (2_000_000_000, 20.0, "luminance", "cd/m2"),
                (2_000_000_000, 0.2, "relative_luminance", "1"),
            ],
            limits=limits,
        )


def test_a_slowly_changing_visual_timeline_compiles(examples: dict[str, Any]) -> None:
    """Visual output that never exceeds three flashes per second passes flash screening."""
    result = _compile_visual_segments(
        examples,
        [(2_000_000_000, 20.0, "luminance", "cd/m2"), (2_000_000_000, 30.0, "luminance", "cd/m2")],
    )
    assert [segment.target.value for segment in result.ir.channels[0].segments] == [20.0, 30.0]
