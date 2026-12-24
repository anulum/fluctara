# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health account lifecycle
"""Bind the Google protocol to the shared tracker lifecycle."""

from fluctara.health_data.connectors.google_inbox import GoogleInbox
from fluctara.health_data.connectors.google_oauth import (
    GoogleHealthOAuth,
    GoogleOAuthError,
    revoke_google_token,
)
from fluctara.health_data.connectors.google_records import GoogleHealthAdapter, google_scopes
from fluctara.health_data.connectors.lifecycle import BoundConnection


class GoogleConnection(BoundConnection):
    """Run Google Health imports under their original grant."""

    _provider = "google_health"
    _label = "Google Health"
    _pending = "google_pending"
    _inbox_type = GoogleInbox
    _adapter = GoogleHealthAdapter
    _oauth_type = GoogleHealthOAuth
    _scopes = staticmethod(google_scopes)
    _revoke = staticmethod(revoke_google_token)
    _revocation_field = "refresh_token"
    _oauth_error = GoogleOAuthError
