# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scope of the privacy choices checked by one request or message
"""Keep what a privacy choice admitted entered until the request or message is handled."""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fluctara.privacy.admissions import choice_admissions


class ChoiceAdmissionMiddleware:
    """Run each HTTP request and each socket message as one operation of the register.

    The erasure after a withdrawal waits for the end of the operation, background tasks of
    the response included. A socket ends it when it waits for its next message, because the
    connection itself lives as long as the client wants.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Retain the application that handles the request.

        Parameters
        ----------
        app : ASGIApp
            Inner application whose routes check the choices.
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one connection, or pass a lifespan event through.

        Parameters
        ----------
        scope : Scope
            ASGI connection scope.
        receive : Receive
            Incoming request or message channel.
        send : Send
            Outgoing response or message channel.
        """
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        with choice_admissions.operation() as operation:

            async def next_message() -> Message:
                """Wait for the next socket message without an admission."""
                with choice_admissions.idle(operation):
                    return await receive()

            await self.app(scope, receive if scope["type"] == "http" else next_message, send)
