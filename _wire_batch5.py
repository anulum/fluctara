"""Properly wire Batch 5 + special routes.

For complex routes: keep in-memory engine for computation,
add ORM engine via Depends(get_db) for DB access.
"""
import re
import os

API = r"C:\fluctara\src\fluctara\api\v1"

# Map of route file -> (module, ORM class)
ROUTES = {
    "expansion.py": ("fluctara.expansion.orm_engine", "ORMExpansionEngine",
                      "fluctara.expansion.engine", "ExpansionEngine"),
    "fnirs.py": ("fluctara.fnirs.orm_engine", "ORMFNIRSEngine",
                  "fluctara.fnirs.engine", "FNIRSEngine"),
    "globalexp.py": ("fluctara.globalexp.orm_engine", "ORMGlobalExpEngine",
                      "fluctara.globalexp.engine", "GlobalExpEngine"),
    "hardwarev2.py": ("fluctara.hardwarev2.orm_engine", "ORMHardwareV2Engine",
                       "fluctara.hardwarev2.engine", "HardwareV2Engine"),
    "hub.py": ("fluctara.hub.orm_engine", "ORMHubEngine",
                "fluctara.hub.engine", "HubEngine"),
    "i18n.py": ("fluctara.i18n.orm_engine", "ORMI18nEngine",
                 "fluctara.i18n.engine", "I18nEngine"),
    "immersive.py": ("fluctara.immersive.orm_engine", "ORMImmersiveEngine",
                      "fluctara.immersive.engine", "ImmersiveEngine"),
    "mobile.py": ("fluctara.mobile.orm_engine", "ORMMobileEngine",
                   "fluctara.mobile.engine", "MobileEngine"),
    "protocolgen.py": ("fluctara.protocolgen.orm_engine", "ORMProtocolGenEngine",
                        "fluctara.protocolgen.engine", "ProtocolGenEngine"),
    "temporal.py": ("fluctara.temporal.orm_engine", "ORMTemporalEngine",
                     "fluctara.temporal.engine", "TemporalEngine"),
    "voice.py": ("fluctara.voice.orm_engine", "ORMVoiceEngine",
                  "fluctara.voice.engine", "VoiceEngine"),
    "webxr.py": ("fluctara.webxr.orm_engine", "ORMWebXREngine",
                  "fluctara.webxr.engine", "WebXREngine"),
    "wellnessai.py": ("fluctara.wellnessai.orm_engine", "ORMWellnessAIEngine",
                       "fluctara.wellnessai.engine", "WellnessAIEngine"),
    "voiceai.py": ("fluctara.voiceai.orm_engine", "ORMVoiceAIEngine",
                    "fluctara.voiceai.engine", "VoiceAIEngine"),
    "therapy.py": ("fluctara.therapy.orm_engine", "ORMTherapyEngine",
                    "fluctara.therapy.engine", "TherapyEngine"),
    "notifications.py": ("fluctara.notifications.orm_engine", "ORMNotificationEngine",
                          "fluctara.notifications.engine", "NotificationEngine"),
    "privacy.py": ("fluctara.privacy.orm_engine", "ORMPrivacyEngine",
                    "fluctara.privacy.engine", "PrivacyEngine"),
    "personalization.py": ("fluctara.personalization.orm_scip", "ORMSCIPEngine",
                            "fluctara.personalization.engine", "PersonalizationEngine"),
}

# Read each original file, then transform it:
# 1. Remove `from dataclasses import asdict` (where ORM returns dicts)
# 2. Replace global _engine + _lazy() with Depends pattern
# 3. Add ORM imports
# 4. Replace _lazy() calls with _get_inmem() calls
# 5. Add `from sqlalchemy.orm import Session` and `from fluctara.db.deps import get_db`

for filename, (orm_mod, orm_cls, inmem_mod, inmem_cls) in ROUTES.items():
    path = os.path.join(API, filename)

    # Read original from git or backup
    # Since we already overwrote some, read from git
    import subprocess
    try:
        original = subprocess.check_output(
            ["git", "show", f"HEAD:{f'src/fluctara/api/v1/{filename}'}"],
            cwd=r"C:\fluctara",
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        # Not in git, read current file
        with open(path, "r") as f:
            original = f.read()
        # If it already has the placeholder, we need the original
        if "_wire_routes" in original or "._" in original:
            print(f"  SKIP {filename} - no original available")
            continue

    # Transform the file
    lines = original.split("\n")
    new_lines = []
    added_imports = False
    removed_lazy = False
    in_lazy_block = False

    for i, line in enumerate(lines):
        # Skip the _engine global and _lazy function
        if line.strip().startswith("_engine:") and "| None" in line:
            removed_lazy = True
            in_lazy_block = False
            continue
        if line.strip().startswith("_engine =") and not "Depends" in line:
            removed_lazy = True
            in_lazy_block = False
            continue
        if "def _lazy()" in line:
            in_lazy_block = True
            continue
        if in_lazy_block:
            if line.strip() == "" and i + 1 < len(lines) and not lines[i+1].startswith(" "):
                in_lazy_block = False
            continue

        # Add imports after the existing imports block
        if not added_imports and line.startswith("router ="):
            # Insert ORM imports before router
            new_lines.append(f"from fluctara.db.deps import get_db")
            new_lines.append(f"from {orm_mod} import {orm_cls}")
            if "from sqlalchemy.orm import Session" not in "\n".join(new_lines):
                # Find where to add it - after fastapi imports
                idx = len(new_lines) - 2
                new_lines.insert(idx, "from sqlalchemy.orm import Session")
            new_lines.append("")
            new_lines.append(line)

            # Add _engine function and _get_inmem
            new_lines.append("")
            new_lines.append("")

            # Keep in-memory engine for computation
            new_lines.append(f"_inmem: {inmem_cls} | None = None")
            new_lines.append("")
            new_lines.append("")
            new_lines.append(f"def _get_inmem() -> {inmem_cls}:")
            new_lines.append(f"    global _inmem")
            new_lines.append(f"    if _inmem is None:")
            new_lines.append(f"        _inmem = {inmem_cls}()")
            new_lines.append(f"    return _inmem")
            new_lines.append("")
            new_lines.append("")
            new_lines.append(f"def _engine(db: Session = Depends(get_db)) -> {orm_cls}:")
            new_lines.append(f"    return {orm_cls}(db=db)")
            new_lines.append("")

            added_imports = True
            continue

        # Replace _lazy() calls with _get_inmem()
        line = line.replace("_lazy()", "_get_inmem()")

        # Replace `asdict(` calls for routes returning ORM engine dicts
        # Keep asdict for in-memory engine returns

        # Add Depends import if not present
        if "from fastapi import" in line and "Depends" not in line:
            line = line.replace("from fastapi import", "from fastapi import Depends,")

        new_lines.append(line)

    content = "\n".join(new_lines)

    # Make sure Depends is imported
    if "Depends" not in content and "from fastapi import" in content:
        content = content.replace(
            "from fastapi import APIRouter",
            "from fastapi import APIRouter, Depends"
        )

    # Ensure Depends is in the fastapi import line
    if "from fastapi import" in content and "Depends" not in content.split("from fastapi import")[1].split("\n")[0]:
        content = re.sub(
            r"from fastapi import ([^\n]+)",
            lambda m: f"from fastapi import Depends, {m.group(1)}" if "Depends" not in m.group(1) else m.group(0),
            content,
            count=1,
        )

    with open(path, "w", newline="\n") as f:
        f.write(content)
    print(f"  {filename}")

print("Done")
