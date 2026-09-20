# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session management example
"""Session store demo: create, update, list, delete sessions.

No Rust engine required — uses pure Python SQLite store.

Usage:
    pip install -e ".[dev]"
    python examples/session_management.py
"""

from fluctara.db.sessions import SessionStore

store = SessionStore()

# Create sessions
s1 = store.create(protocol_id="instant_calm", state={"phase": "baseline"})
s2 = store.create(protocol_id="deep_focus")
s3 = store.create(protocol_id="sleep_induction")
print(f"Created 3 sessions: {s1.id}, {s2.id}, {s3.id}")

# Update a session with EVS results
updated = store.update(
    s1.id,
    duration_s=600.0,
    evs_grade="A",
    evs_avg=82.5,
    evs_peak=94.0,
    state={"phase": "complete", "verified": True},
)
if updated is None:
    raise RuntimeError(f"session {s1.id} disappeared before it could be updated")
print(f"Updated {updated.id}: duration={updated.duration_s}s, grade={updated.evs_grade}")

# List recent sessions
recent = store.list_recent(limit=10)
print(f"\nRecent sessions ({len(recent)}):")
for s in recent:
    d = store.to_dict(s)
    proto, dur, grade = d["protocol_id"], d["duration_s"], d["evs_grade"]
    print(f"  {d['id']}  proto={proto:<20}  dur={dur:.0f}s  grade={grade}")

# Delete one
deleted = store.delete(s3.id)
print(f"\nDeleted {s3.id}: {deleted}")

# Verify deletion
remaining = store.list_recent()
print(f"Remaining sessions: {len(remaining)}")

store.close()
