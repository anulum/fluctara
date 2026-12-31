# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Retention of XR rooms and guest memberships
"""Keep hosts and guests independent in each compatibility room catalogue.

The two API versions differ in how they treat a repeated join at capacity.
Their routes keep that decision and hold their lock for each operation here.
"""

from __future__ import annotations

from typing import Any

from fluctara.api.retention import AccountOrder, AccountRecords, checked


class HostedRooms(AccountRecords[str, dict[str, Any]]):
    """Retain rooms by host, with an independent limit for each guest's visits."""

    def __init__(self) -> None:
        """Start a room catalogue and its guest index."""
        super().__init__(lambda _, room: room["host_user_id"], self._release)
        self._visits: AccountOrder[str] = AccountOrder()

    def _release(self, room_id: str, room: dict[str, Any]) -> None:
        """Forget each visit when the host loses the room."""
        for guest in room["participants"]:
            self._visits.discard(guest, room_id)

    def join(self, room: dict[str, Any], user_id: str) -> None:
        """Admit a new participant after the route has confirmed room capacity."""
        joined = [*room["participants"], user_id]
        checked({**room, "participants": joined})
        if user_id != room["host_user_id"]:
            previous = self._visits.add(user_id, room["room_id"])
            if previous is not None:
                self[previous]["participants"].remove(user_id)
        room["participants"] = joined

    def leave(self, room: dict[str, Any], user_id: str) -> None:
        """Remove a participant while keeping the host's room available."""
        if user_id in room["participants"]:
            room["participants"].remove(user_id)
            self._visits.discard(user_id, room["room_id"])

    def forget(self, user_id: str) -> int:
        """Erase this account's rooms and remove it as a guest in other rooms."""
        owned = self.keys_for(user_id)
        for room_id in owned:
            self._release(room_id, self.pop(room_id))
        visited = self._visits.forget(user_id)
        for room_id in visited:
            self[room_id]["participants"].remove(user_id)
        return len(owned) + len(visited)
