"""Where the questionnaire gets the signed-in participant's ID.

The sign-in method still needs team agreement, so the questionnaire depends
only on this interface. The authentication code provides an implementation
that reads the ID from its own verified session state, never from a form field
or query parameter, and passes it to create_app(identity=...).

Until then the default reports that nobody is signed in, so every
questionnaire page refuses access.
"""

from typing import Protocol


class ParticipantIdentity(Protocol):
    def current_participant_id(self) -> str | None:
        """Return the verified participant ID for this request, or None."""
        ...


class AuthenticationNotConfigured:
    """Default identity: nobody is signed in, so access fails closed."""

    def current_participant_id(self) -> str | None:
        return None
