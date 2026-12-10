"""Server-side storage for draft questionnaire answers.

Draft answers are personal well-being data, so they are kept on the server and
never in Flask's client-side session cookie. The production implementation and
how long drafts are kept still need team agreement. Until a store is
configured, the questionnaire shows the service-unavailable page instead of
falling back to the browser.
"""

from typing import Protocol


class DraftStorageError(Exception):
    """A draft could not be read or saved."""


class DraftStore(Protocol):
    """Draft answers for one participant in one survey, keyed by question key.

    All operations must raise DraftStorageError when storage fails.
    """

    def get_answers(self, survey_id: str, participant_id: str) -> dict[str, int]:
        """Return a copy of the participant's saved draft answers."""
        ...

    def save_answer(
        self, survey_id: str, participant_id: str, key: str, value: int
    ) -> None:
        """Save or replace one draft answer."""
        ...

    def clear(self, survey_id: str, participant_id: str) -> None:
        """Remove the participant's draft answers."""
        ...
