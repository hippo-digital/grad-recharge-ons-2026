"""Survey state decisions and the contract for an atomic persistence adapter."""

import logging
from collections.abc import Mapping
from enum import Enum
from typing import Literal, Protocol

logger = logging.getLogger(__name__)


class SurveyOutcome(Enum):
    ELIGIBLE = "eligible"
    COMPLETED = "completed"
    CLOSED = "closed"
    SUBMITTED = "submitted"
    STORAGE_FAILURE = "storage_failure"


class SurveyStorageError(Exception):
    """A persistence operation failed or its result could not be determined."""


class SurveyStateStore(Protocol):
    """Persistence interface to be implemented by the shared storage layer.

    All operations must raise SurveyStorageError when storage fails.
    """

    def is_open(self, survey_id: str) -> bool:
        """Return whether the survey is currently open."""
        ...

    def is_completed(self, survey_id: str, participant_id: str) -> bool:
        """Return whether the participant has already submitted this survey."""
        ...

    def submit_final_answers(
        self, survey_id: str, participant_id: str, answers: Mapping[str, object]
    ) -> Literal[
        SurveyOutcome.SUBMITTED, SurveyOutcome.COMPLETED, SurveyOutcome.CLOSED
    ]:
        """Check state and persist the final answers in one atomic operation.

        Completed takes precedence over closed. The adapter must serialize this
        operation with survey closure, prevent concurrent duplicate submissions,
        and never change submitted answers. It must raise SurveyStorageError on
        storage failure, including when the commit outcome is unknown.
        """
        ...


class SurveyStateService:
    def __init__(self, store: SurveyStateStore) -> None:
        self._store = store

    def get_status(self, survey_id: str, participant_id: str) -> SurveyOutcome:
        """Return a display decision; submission must recheck state atomically."""
        try:
            completed = self._store.is_completed(survey_id, participant_id)
            if not isinstance(completed, bool):
                raise SurveyStorageError("Invalid completion state returned by store")
            if completed:
                return SurveyOutcome.COMPLETED
            is_open = self._store.is_open(survey_id)
            if not isinstance(is_open, bool):
                raise SurveyStorageError("Invalid availability state returned by store")
            if not is_open:
                return SurveyOutcome.CLOSED
        except SurveyStorageError:
            logger.exception("Could not read survey state")
            return SurveyOutcome.STORAGE_FAILURE
        return SurveyOutcome.ELIGIBLE

    def submit_final_answers(
        self, survey_id: str, participant_id: str, answers: Mapping[str, object]
    ) -> SurveyOutcome:
        """Submit through the adapter's atomic operation, not a prior status check."""
        try:
            outcome = self._store.submit_final_answers(
                survey_id, participant_id, answers
            )
        except SurveyStorageError:
            logger.exception("Could not determine survey submission outcome")
            return SurveyOutcome.STORAGE_FAILURE

        if outcome not in (
            SurveyOutcome.SUBMITTED,
            SurveyOutcome.COMPLETED,
            SurveyOutcome.CLOSED,
        ):
            raise ValueError("Invalid submission outcome from survey state store")
        return outcome
