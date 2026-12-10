"""Where the questionnaire gets the signed-in participant's ID.

The sign-in method still needs team agreement, so the questionnaire depends
only on this interface. The authentication code provides an implementation
that reads the ID from its own verified session state, never from a form field
or query parameter, and passes it to create_app(identity=...).

Until then the default reports that nobody is signed in, so every
questionnaire page refuses access.
"""

from typing import Protocol


class SessionRevocationError(Exception):
    """The server-side session could not be confirmed as revoked."""


class ParticipantIdentity(Protocol):
    def current_participant_id(self) -> str | None:
        """Return the verified participant ID for this request, or None."""
        ...

    def end_session(self) -> None:
        """Sign the current participant out, on the server.

        Called by the sign-out route before it clears the Flask session
        cookie. Clearing the cookie alone does not revoke a session: a copy of
        the old signed cookie would still be accepted. The implementation must
        therefore invalidate its server-side session record, so that a
        replayed cookie no longer identifies anyone.

        Failure contract:

        - Return only once the session is revoked, or when there was none.
          It must be safe to call when nobody is signed in.
        - If revocation fails or its result is unknown (for example the
          session store is unreachable), raise SessionRevocationError. Never
          return as if it succeeded.
        - Exception messages must not contain session references, tokens,
          participant IDs or credentials. The sign-out route logs exception
          types only, but other handlers may not.

        The sign-out route treats any exception as a failed revocation: it
        still clears this browser's cookie, but tells the participant that
        sign-out could not be confirmed, and never shows "You have signed out".
        """
        ...


class AuthenticationNotConfigured:
    """Default identity: nobody is signed in, so access fails closed."""

    def current_participant_id(self) -> str | None:
        return None

    def end_session(self) -> None:
        return None
