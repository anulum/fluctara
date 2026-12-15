# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Which stores seal their rows at rest
"""Every store that keeps a person's body or mind seals its payload at rest.

At-rest sealing is opt-in per store (``_seal_at_rest``), which means a store added tomorrow is
unsealed until somebody remembers — and the tracker store, added this morning, proved exactly
that. This test names the engines whose rows describe a person's health and fails when one of
them stops sealing, so the property is checked rather than remembered.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil

import fluctara
from fluctara.db.persistent import PersistentEngineMixin

#: Engines whose rows describe a person's body or mind. Sealing is not optional for them.
HEALTH_ENGINES = frozenset(
    {
        "advancedai",
        "analytics",
        "audio_schedule",
        "breath_resonance",
        "calibration_passports",
        "clinicalcert",
        "clinicalcore_compat",
        "clinicalvalidation",
        "cognitive_results",
        "coherencehealing",
        "consumer_output_compatibility",
        "cymatics_workspace",
        "datacollection",
        "enterprise_suite",
        "federated",
        "federated_compat",
        "fnirs",
        "group",
        "hardwarev2",
        "health_connectors",
        "health_data",
        "healthanalytics_compat",
        "i18n",
        "intelligence_adaptive",
        "intelligence_coach",
        "intelligence_dose",
        "intelligence_optimizer",
        "intelligence_washout",
        "lif_workspace",
        "multiperson_compat",
        "personalization",
        "predictive",
        "profile_io",
        "protocol_templates",
        "protocols",
        "reporting",
        "research",
        "researchcollab",
        "scip_compat",
        "sdk_suite",
        "sleep",
        "ssgf_workspace",
        "temporal",
        "therapy",
        "therapy_compat",
        "visual_calibration_profiles",
        "voice",
        "voiceai",
        "webxr",
        "wellnessai",
    }
)


def _stores() -> dict[str, bool]:
    """Return every persistent store's engine name and whether it seals at rest."""
    sealing: dict[str, bool] = {}
    for module_info in pkgutil.walk_packages(fluctara.__path__, "fluctara."):
        name = module_info.name
        if ".migrations" in name or "edge_runtime" in name or name.endswith(".cli"):
            continue
        try:
            module = importlib.import_module(name)
        except Exception:  # pragma: no cover - a module that cannot import cannot declare a store
            continue
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if not issubclass(obj, PersistentEngineMixin) or obj is PersistentEngineMixin:
                continue
            engine = str(getattr(obj, "_engine_name", ""))
            if not engine:
                continue
            sealing[engine] = sealing.get(engine, False) or bool(
                getattr(obj, "_seal_at_rest", False)
            )
    return sealing


def test_every_health_engine_seals_its_rows() -> None:
    """A store holding health data seals at rest; a new one must be added here deliberately."""
    sealing = _stores()
    missing = sorted(engine for engine in HEALTH_ENGINES if engine not in sealing)
    assert missing == [], f"named engines no store declares: {missing}"
    unsealed = sorted(engine for engine in HEALTH_ENGINES if not sealing[engine])
    assert unsealed == [], f"health engines storing plaintext: {unsealed}"


def test_the_named_set_is_the_set_that_seals() -> None:
    """Nothing seals outside the named set, so the list stays the truth about what is sealed.

    A store that begins sealing without being named here is either health data that belongs in
    the set, or a store whose classification changed; either way the decision is recorded rather
    than discovered later.
    """
    sealing = _stores()
    sealed = {engine for engine, seals in sealing.items() if seals}
    assert sealed == set(HEALTH_ENGINES)
