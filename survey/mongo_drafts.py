"""MongoDB storage for unfinished questionnaire answers (the DraftStore).

Collection "survey_drafts", at most one document per survey and participant
(unique index):

    survey_id, participant_id   the verified participant and configured survey
    answers                     {question key: whole number 0-10}
    created_at, updated_at
    expires_at                  updated_at + DRAFT_RETENTION; a TTL index
                                deletes the document after it

Each answer is saved with its own atomic "$set", so two browser tabs saving
different questions at the same time do not overwrite each other. The final
submission (survey/mongo_survey_state.py) is unchanged: it never reads this
collection. The routes pass it the answers they read from here.

DRAFT_RETENTION is a provisional value for this integration candidate. It
has not been agreed with the stakeholders (see docs/data-privacy.md). It must
be at least the two-week invitation validity: a draft is last changed after
the participant signed in, so it then outlives the invitation. 30 days
matches DRAFT_EXPIRY_DAYS on Isaac's integration/sign-in-and-survey (0771ed0).
"""

import threading
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone

from pymongo import ASCENDING, ReadPreference
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError
from pymongo.write_concern import WriteConcern

from survey.drafts import DraftStorageError

COLLECTION = "survey_drafts"
# Provisional, not stakeholder-approved. At least INVITATION_VALIDITY.
DRAFT_RETENTION = timedelta(days=30)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def check_draft_answer(allowed_keys: frozenset, key: object, value: object) -> None:
    """Refuse anything the questionnaire routes would never save.

    The routes already validate answers. This second check also stops a key
    such as "a.b" or "$x" from becoming a MongoDB field path.
    """
    if key not in allowed_keys:
        raise ValueError("Unknown question key")
    if type(value) is not int or not 0 <= value <= 10:
        raise ValueError("A draft answer must be a whole number from 0 to 10")


class MongoDraftStore:
    def __init__(
        self,
        database: Database,
        question_keys: Iterable[str],
        *,
        retention: timedelta = DRAFT_RETENTION,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._allowed_keys = frozenset(question_keys)
        self._retention = retention
        self._clock = clock
        self._drafts = database.with_options(
            read_preference=ReadPreference.PRIMARY,
            write_concern=WriteConcern("majority"),
        )[COLLECTION]
        try:
            self._drafts.create_index(
                [("survey_id", ASCENDING), ("participant_id", ASCENDING)],
                unique=True,
                name="draft_survey_participant_unique",
            )
            self._drafts.create_index(
                "expires_at", expireAfterSeconds=0, name="draft_expiry"
            )
        except PyMongoError as exc:
            raise DraftStorageError("Could not prepare draft storage") from exc

    def get_answers(self, survey_id: str, participant_id: str) -> dict[str, int]:
        try:
            draft = self._drafts.find_one(
                {
                    "survey_id": survey_id,
                    "participant_id": participant_id,
                    "expires_at": {"$gt": self._clock()},
                },
                projection={"answers": 1},
            )
        except PyMongoError as exc:
            raise DraftStorageError("Could not read draft answers") from exc
        answers = (draft or {}).get("answers") or {}
        # Return only well-formed answers; the routes re-check them anyway.
        return {
            key: value
            for key, value in answers.items()
            if key in self._allowed_keys and type(value) is int and 0 <= value <= 10
        }

    def save_answer(
        self, survey_id: str, participant_id: str, key: str, value: int
    ) -> None:
        check_draft_answer(self._allowed_keys, key, value)
        now = self._clock()
        owner = {"survey_id": survey_id, "participant_id": participant_id}
        try:
            # An expired draft the TTL monitor has not removed yet must not
            # come back to life with its old answers.
            self._drafts.delete_one({**owner, "expires_at": {"$lte": now}})
            update = {
                "$set": {
                    f"answers.{key}": value,
                    "updated_at": now,
                    "expires_at": now + self._retention,
                },
                "$setOnInsert": {"created_at": now},
            }
            try:
                self._drafts.update_one(owner, update, upsert=True)
            except DuplicateKeyError:
                # Two first saves raced; the other created the document.
                self._drafts.update_one(owner, update, upsert=True)
        except PyMongoError as exc:
            raise DraftStorageError("Could not save the draft answer") from exc

    def clear(self, survey_id: str, participant_id: str) -> None:
        try:
            self._drafts.delete_one(
                {"survey_id": survey_id, "participant_id": participant_id}
            )
        except PyMongoError as exc:
            raise DraftStorageError("Could not delete draft answers") from exc


class MemoryDraftStore:
    """Thread-safe, process-local DraftStore with the same checks and expiry.

    For tests and the local demonstration only. The app refuses it outside
    debug or testing mode.
    """

    local_demo_only = True

    def __init__(
        self,
        question_keys: Iterable[str],
        *,
        retention: timedelta = DRAFT_RETENTION,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._allowed_keys = frozenset(question_keys)
        self._retention = retention
        self._clock = clock
        self._lock = threading.Lock()
        self.drafts: dict[tuple[str, str], dict] = {}
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise DraftStorageError("Simulated draft storage failure")

    def get_answers(self, survey_id, participant_id) -> dict[str, int]:
        self._check()
        with self._lock:
            draft = self.drafts.get((survey_id, participant_id))
            if draft is None or draft["expires_at"] <= self._clock():
                return {}
            return dict(draft["answers"])

    def save_answer(self, survey_id, participant_id, key, value) -> None:
        check_draft_answer(self._allowed_keys, key, value)
        self._check()
        now = self._clock()
        with self._lock:
            draft = self.drafts.get((survey_id, participant_id))
            if draft is None or draft["expires_at"] <= now:
                draft = {"answers": {}}
                self.drafts[(survey_id, participant_id)] = draft
            draft["answers"][key] = value
            draft["expires_at"] = now + self._retention

    def clear(self, survey_id, participant_id) -> None:
        self._check()
        with self._lock:
            self.drafts.pop((survey_id, participant_id), None)
