# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Accessibility Substitution Atlas Tests
"""Contract and moderation regressions for server-held substitution recipes."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

import fluctara.personalization.substitution_atlas as substitution_atlas_module
from fluctara.personalization.substitution_atlas import (
    SubstitutionAtlasError,
    load_accessibility_substitution_atlas,
    load_accessibility_substitution_atlas_v2,
    resolve_accessibility_substitution_recipe,
)
from fluctara.personalization.substitution_contracts import (
    AccessibilitySubstitutionAtlas,
    accessibility_substitution_atlas_digest,
    canonical_accessibility_substitution_atlas_json,
)

AT = datetime(2026, 8, 28, 2, tzinfo=UTC)
ATLAS_PATH = Path("src/fluctara/personalization/substitution_atlas_v1.json")
SCHEMA_PATH = Path("schemas/fluctara.accessibility-substitution-atlas.v1.schema.json")


def _raw_atlas() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(ATLAS_PATH.read_text(encoding="utf-8")))


def _authenticate(payload: dict[str, Any]) -> dict[str, Any]:
    body = deepcopy(payload)
    body.pop("atlas_sha256", None)
    encoded = json.dumps(
        body,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    payload["atlas_sha256"] = hashlib.sha256(encoded).hexdigest()
    return payload


def test_packaged_atlas_is_authenticated_canonical_and_cached() -> None:
    atlas = load_accessibility_substitution_atlas()
    assert atlas is load_accessibility_substitution_atlas()
    assert atlas.atlas_sha256 == accessibility_substitution_atlas_digest(atlas)
    assert (
        AccessibilitySubstitutionAtlas.model_validate_json(
            canonical_accessibility_substitution_atlas_json(atlas)
        )
        == atlas
    )
    assert tuple(recipe.recipe_id for recipe in atlas.recipes) == (
        "alternative.audio-to-tactile",
        "alternative.audio-to-visual",
        "alternative.sensory-to-text",
        "alternative.tactile-to-visual",
        "alternative.visual-to-tactile",
    )


def test_published_schema_validates_the_packaged_atlas() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(_raw_atlas())
    assert schema["$id"].endswith("fluctara.accessibility-substitution-atlas.v1.schema.json")


def test_loader_falls_back_to_adjacent_source_resource(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class MissingResource:
        name = "substitution_atlas_v1.json"

        def read_text(self, *, encoding: str) -> str:
            assert encoding == "utf-8"
            raise FileNotFoundError

    class MissingPackage:
        @staticmethod
        def joinpath(name: str) -> MissingResource:
            assert name == "substitution_atlas_v1.json"
            return MissingResource()

    load_accessibility_substitution_atlas.cache_clear()
    monkeypatch.setattr(substitution_atlas_module, "files", lambda _package: MissingPackage())
    try:
        assert load_accessibility_substitution_atlas().atlas_sha256 == _raw_atlas()["atlas_sha256"]
    finally:
        load_accessibility_substitution_atlas.cache_clear()


def test_active_reviewed_recipe_resolves_at_current_instant() -> None:
    atlas = load_accessibility_substitution_atlas()
    recipe = resolve_accessibility_substitution_recipe(
        atlas,
        "alternative.audio-to-visual",
        AT,
    )
    assert recipe.outcome_equivalence is False
    assert recipe.evidence_label.value == "engineering_contract_only"
    assert recipe.uncertainty == "unquantified"
    assert recipe.required_setup_ids == (
        "current_instrument_visual_calibration",
        "qualified_target_route",
    )


def test_unknown_recipe_fails_closed() -> None:
    with pytest.raises(SubstitutionAtlasError) as caught:
        resolve_accessibility_substitution_recipe(
            load_accessibility_substitution_atlas(),
            "alternative.absent",
            AT,
        )
    assert caught.value.code == "substitution_recipe_unknown"


def test_resolution_time_requires_explicit_offset() -> None:
    with pytest.raises(SubstitutionAtlasError) as caught:
        resolve_accessibility_substitution_recipe(
            load_accessibility_substitution_atlas(),
            "alternative.audio-to-visual",
            datetime(2026, 8, 28, 2),
        )
    assert caught.value.code == "substitution_time_invalid"


def test_suspended_atlas_cannot_authorise_a_recipe() -> None:
    payload = _raw_atlas()
    payload["review"]["state"] = "suspended"
    atlas = AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))
    with pytest.raises(SubstitutionAtlasError) as caught:
        resolve_accessibility_substitution_recipe(atlas, "alternative.audio-to-visual", AT)
    assert caught.value.code == "substitution_atlas_unapproved"


def test_expired_atlas_review_cannot_authorise_a_recipe() -> None:
    with pytest.raises(SubstitutionAtlasError) as caught:
        resolve_accessibility_substitution_recipe(
            load_accessibility_substitution_atlas(),
            "alternative.audio-to-visual",
            datetime(2027, 8, 28, 2, tzinfo=UTC),
        )
    assert caught.value.code == "substitution_atlas_review_stale"


def test_withdrawn_recipe_cannot_be_selected() -> None:
    payload = _raw_atlas()
    payload["recipes"][1]["lifecycle"] = "withdrawn"
    atlas = AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))
    with pytest.raises(SubstitutionAtlasError) as caught:
        resolve_accessibility_substitution_recipe(atlas, "alternative.audio-to-visual", AT)
    assert caught.value.code == "substitution_recipe_unapproved"


def test_expired_recipe_review_cannot_be_selected() -> None:
    payload = _raw_atlas()
    payload["recipes"][1]["review"]["expires_at"] = "2026-08-28T01:50:00Z"
    atlas = AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))
    with pytest.raises(SubstitutionAtlasError) as caught:
        resolve_accessibility_substitution_recipe(
            atlas,
            "alternative.audio-to-visual",
            datetime(2026, 8, 28, 2, tzinfo=UTC),
        )
    assert caught.value.code == "substitution_recipe_review_stale"


def test_atlas_rejects_content_changed_without_digest_update() -> None:
    payload = _raw_atlas()
    payload["recipes"][1]["sensory_load"] = "low"
    with pytest.raises(ValidationError, match="atlas_sha256"):
        AccessibilitySubstitutionAtlas.model_validate(payload)


def test_atlas_rejects_duplicate_recipe_identity() -> None:
    payload = _raw_atlas()
    payload["recipes"].append(deepcopy(payload["recipes"][-1]))
    with pytest.raises(ValidationError, match="unique and ascending"):
        AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))


def test_text_recipe_must_be_non_stimulatory_and_load_free() -> None:
    payload = _raw_atlas()
    text_recipe = payload["recipes"][2]
    text_recipe["target_modality_ids"] = ["visual_display"]
    with pytest.raises(ValidationError, match="explicitly non-stimulatory"):
        AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))


def test_review_window_must_be_ordered() -> None:
    payload = _raw_atlas()
    payload["review"]["expires_at"] = payload["review"]["reviewed_at"]
    with pytest.raises(ValidationError, match="expiry must follow"):
        AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))


def test_review_times_require_an_explicit_offset() -> None:
    payload = _raw_atlas()
    payload["review"]["reviewed_at"] = "2026-08-28T00:00:00"
    with pytest.raises(ValidationError, match="UTC offset"):
        AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        (
            {"required_target_tags": [], "target_modality_ids": []},
            "target modality or target tag",
        ),
        ({"sensory_load": "low"}, "declare no sensory load"),
        (
            {
                "requested_preference": "visual",
                "required_target_tags": ["text"],
                "target_modality_ids": [],
            },
            "actuating alternatives must declare a target modality",
        ),
    ],
)
def test_recipe_target_contracts_fail_closed(
    updates: dict[str, Any],
    message: str,
) -> None:
    payload = _raw_atlas()
    payload["recipes"][2].update(updates)
    with pytest.raises(ValidationError, match=message):
        AccessibilitySubstitutionAtlas.model_validate(_authenticate(payload))


ATLAS_V2_PATH = Path("src/fluctara/personalization/substitution_atlas_v2.json")
SCHEMA_V2_PATH = Path("schemas/fluctara.accessibility-substitution-atlas.v2.schema.json")


def _raw_atlas_v2() -> dict[str, Any]:
    """Return the raw packaged v2 substitution atlas dictionary."""

    return cast(dict[str, Any], json.loads(ATLAS_V2_PATH.read_text(encoding="utf-8")))


def test_packaged_v2_atlas_is_authenticated_canonical_and_cached() -> None:
    """Verify the v2 substitution atlas preserves v1 recipes and adds all v2 cross-modal rules."""

    atlas = load_accessibility_substitution_atlas_v2()
    assert atlas is load_accessibility_substitution_atlas_v2()
    assert atlas.version == 2
    assert atlas.schema_id == "fluctara.accessibility-substitution-atlas.v2"
    assert atlas.atlas_sha256 == accessibility_substitution_atlas_digest(atlas)
    assert (
        AccessibilitySubstitutionAtlas.model_validate_json(
            canonical_accessibility_substitution_atlas_json(atlas)
        )
        == atlas
    )
    assert tuple(recipe.recipe_id for recipe in atlas.recipes) == (
        "alternative.audio-air-to-bone",
        "alternative.audio-to-tactile",
        "alternative.audio-to-visual",
        "alternative.binaural-to-monaural",
        "alternative.binaural-to-spatial-am",
        "alternative.binaural-to-tactile",
        "alternative.high-sensory-load-to-gentle",
        "alternative.sensory-to-text",
        "alternative.tactile-to-visual",
        "alternative.visual-to-audio",
        "alternative.visual-to-tactile",
    )


def test_published_v2_schema_validates_the_packaged_v2_atlas() -> None:
    """Confirm the Draft 2020-12 v2 JSON Schema validates the packaged v2 atlas."""

    schema = json.loads(SCHEMA_V2_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(_raw_atlas_v2())
    assert schema["$id"].endswith("fluctara.accessibility-substitution-atlas.v2.schema.json")


def test_v2_loader_falls_back_to_adjacent_source_resource(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Confirm the v2 loader falls back cleanly to the adjacent source JSON file."""

    class MissingResource:
        name = "substitution_atlas_v2.json"

        def read_text(self, *, encoding: str) -> str:
            assert encoding == "utf-8"
            raise FileNotFoundError

    class MissingPackage:
        @staticmethod
        def joinpath(name: str) -> MissingResource:
            assert name == "substitution_atlas_v2.json"
            return MissingResource()

    load_accessibility_substitution_atlas_v2.cache_clear()
    monkeypatch.setattr(substitution_atlas_module, "files", lambda _package: MissingPackage())
    try:
        assert (
            load_accessibility_substitution_atlas_v2().atlas_sha256
            == _raw_atlas_v2()["atlas_sha256"]
        )
    finally:
        load_accessibility_substitution_atlas_v2.cache_clear()


def test_atlas_rejects_schema_and_version_mismatch() -> None:
    """Reject v1 schema with version != 1 and v2 schema with version < 2."""

    bad_v1 = _raw_atlas()
    bad_v1["version"] = 2
    with pytest.raises(ValidationError, match="v1 substitution atlas schema requires version 1"):
        AccessibilitySubstitutionAtlas.model_validate(_authenticate(bad_v1))

    bad_v2 = _raw_atlas_v2()
    bad_v2["version"] = 1
    with pytest.raises(ValidationError, match="v2 substitution atlas schema requires version >= 2"):
        AccessibilitySubstitutionAtlas.model_validate(_authenticate(bad_v2))
