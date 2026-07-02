# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Platform Extended

from __future__ import annotations

from fluctara.platform.cloud_sync import CloudSyncEngine
from fluctara.platform.membership import Tier, check_api_path, check_feature
from fluctara.platform.onboarding import OnboardingProfile, UserGoal, process_onboarding
from fluctara.platform.presets import BUILT_IN, PresetManager
from fluctara.platform.profile_io import ExportFormat, export_profile, import_profile

# --- Membership ---


def test_tier_ordering():
    assert Tier.FREE < Tier.PREMIUM < Tier.PRO < Tier.ENTERPRISE


def test_feature_gate_premium():
    assert check_feature(Tier.PREMIUM, "expert_mode")
    assert not check_feature(Tier.FREE, "expert_mode")


def test_feature_gate_pro():
    assert check_feature(Tier.PRO, "clinical_protocols")
    assert not check_feature(Tier.PREMIUM, "clinical_protocols")


def test_api_path_gate():
    assert check_api_path(Tier.ENTERPRISE, "/api/v1/sessions")
    assert check_api_path(Tier.FREE, "/api/v1/audio")
    assert not check_api_path(Tier.PREMIUM, "/api/v3/ai-voice/status")
    assert check_api_path(Tier.PRO, "/api/v3/ai-voice/status")


# --- Cloud Sync ---


def test_backup_and_restore():
    sync = CloudSyncEngine()
    backup = sync.backup_session("u1", "s1", {"data": 42})
    assert backup.checksum != ""
    restored = sync.restore_backup(backup.backup_id, "u1")
    assert restored == {"data": 42}


def test_share_and_browse():
    sync = CloudSyncEngine()
    shared = sync.share_protocol(
        "author1",
        "Test Protocol",
        "desc",
        {"freq": 10},
        "public",
    )
    assert shared.protocol_id
    protocols = sync.browse_protocols()
    assert len(protocols) == 1


def test_rate_protocol():
    sync = CloudSyncEngine()
    shared = sync.share_protocol(
        "author1",
        "Test",
        "d",
        {},
        "public",
    )
    assert sync.rate_protocol(shared.protocol_id, 4.5)
    assert not sync.rate_protocol("nonexistent", 3.0)


# --- Presets ---


def test_builtin_presets():
    assert "deep_relaxation" in BUILT_IN
    assert "gamma_40hz" in BUILT_IN


def test_preset_manager_crud():
    mgr = PresetManager()
    p = mgr.create_user_preset("My Beat", 10.0, 200.0, 20)
    assert mgr.get_preset(p.preset_id) is not None
    assert mgr.delete_user_preset(p.preset_id)
    assert mgr.get_preset(p.preset_id) is None


def test_preset_search():
    mgr = PresetManager()
    results = mgr.search("relaxation")
    assert len(results) > 0


# --- Onboarding ---


def test_onboarding_success():
    profile = OnboardingProfile(
        user_id="u1",
        goals=[UserGoal.SLEEP],
        accepts_terms=True,
    )
    result = process_onboarding(profile)
    assert result.completed
    assert result.recommended_preset == "sleep_induction"


def test_onboarding_rejected_without_terms():
    profile = OnboardingProfile(user_id="u1", accepts_terms=False)
    result = process_onboarding(profile)
    assert not result.completed


def test_onboarding_epilepsy_safety():
    profile = OnboardingProfile(
        user_id="u1",
        goals=[UserGoal.PERFORMANCE],
        contraindications=["epilepsy"],
        accepts_terms=True,
    )
    result = process_onboarding(profile)
    assert result.completed
    assert result.recommended_preset != "gamma_40hz"
    assert any("epilepsy" in w.lower() for w in result.warnings)


# --- Profile IO ---


def test_export_import_json():
    data = {"identity": {"name": "test"}, "preferences": {"volume": 0.8}}
    exported = export_profile(data, ExportFormat.JSON)
    assert exported.checksum != ""
    imported = import_profile(exported.data, ExportFormat.JSON)
    assert imported.success
    assert "identity" in imported.sections_imported


def test_export_import_portable():
    data = {"goals": {"primary": "sleep"}}
    exported = export_profile(data, ExportFormat.PORTABLE)
    imported = import_profile(exported.data, ExportFormat.PORTABLE)
    assert imported.success


def test_import_invalid_data():
    result = import_profile("not json")
    assert not result.success
    assert len(result.warnings) > 0
