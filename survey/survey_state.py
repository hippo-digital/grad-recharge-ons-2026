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


def error_types(exc: BaseException) -> str:
    """Name the exception and its causes, without their messages.

    Driver error messages can quote stored values, such as a participant ID
    in a duplicate-key error, or connection details. Logs record only the
    exception types, for example "SurveyStorageError <- OperationFailure".
    """
    names = []
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        names.append(type(exc).__name__)
        exc = exc.__cause__ or exc.__context__
    return " <- ".join(names)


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

    @property
    def store(self) -> SurveyStateStore:
        """The persistence adapter, so the app can refuse test-only stores."""
        return self._store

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
        except SurveyStorageError as exc:
            logger.error("Could not read survey state (%s)", error_types(exc))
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
        except SurveyStorageError as exc:
            logger.error(
                "Could not determine survey submission outcome (%s)", error_types(exc)
            )
            return SurveyOutcome.STORAGE_FAILURE

        if outcome not in (
            SurveyOutcome.SUBMITTED,
            SurveyOutcome.COMPLETED,
            SurveyOutcome.CLOSED,
        ):
            raise ValueError("Invalid submission outcome from survey state store")
        return outcome
