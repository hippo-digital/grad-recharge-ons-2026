"""The signed-in participant, for the questionnaire.

The sign-in page (survey/auth/routes.py) puts the participant ID in the
session only after the access code is checked against its hash. The Flask
session cookie is signed with FLASK_SECRET_KEY, so a browser can't change it.
"""

from flask import session

SESSION_KEY = "participant_id"


class SessionParticipantIdentity:
    """ParticipantIdentity that reads the ID the sign-in page verified."""

    def current_participant_id(self) -> str | None:
        participant_id = session.get(SESSION_KEY)
        return participant_id if isinstance(participant_id, str) else None
