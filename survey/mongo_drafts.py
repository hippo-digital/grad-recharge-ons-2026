"""MongoDB storage for draft questionnaire answers.

Drafts are kept in the "survey_drafts" collection, one document per survey
and participant:

    {survey_id, participant_id, answers: {question_key: 0-10}, updated_at}

A draft is deleted after a successful submission (see survey/routes.py), and
MongoDB deletes any draft not changed for DRAFT_EXPIRY_DAYS. This expiry is a
provisional default: see "Outstanding privacy requirements for draft answers"
in the README.

The connection is opened on first use, so the app starts even if MongoDB is
down. Every storage problem raises DraftStorageError, which the questionnaire
shows as "Service temporarily unavailable".
"""

import os
import re
import threading
from datetime import datetime, timezone

from pymongo import ASCENDING, MongoClient
from pymongo.errors import PyMongoError

from survey.drafts import DraftStorageError

COLLECTION = "survey_drafts"
DRAFT_EXPIRY_DAYS = 30
# Question keys become field names, so allow only plain names.
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class MongoDraftStore:
    def __init__(self, collection=None):
        """Pass a collection in tests. Otherwise it is created on first use."""
        self._collection = collection
        self._lock = threading.Lock()

    def _drafts(self):
        if self._collection is not None:
            return self._collection
        with self._lock:
            if self._collection is None:
                self._collection = _connect()
        return self._collection

    @staticmethod
    def _filter(survey_id: str, participant_id: str) -> dict:
        return {"survey_id": survey_id, "participant_id": participant_id}

    def get_answers(self, survey_id: str, participant_id: str) -> dict[str, int]:
        drafts = self._drafts()
        try:
            document = drafts.find_one(
                self._filter(survey_id, participant_id), projection={"answers": 1}
            )
        except PyMongoError as exc:
            raise DraftStorageError("Could not read draft answers") from exc
        if document is None:
            return {}
        return dict(document.get("answers") or {})

    def save_answer(
        self, survey_id: str, participant_id: str, key: str, value: int
    ) -> None:
        if not KEY_PATTERN.match(key):
            raise ValueError("Invalid question key")
        drafts = self._drafts()
        try:
            drafts.update_one(
                self._filter(survey_id, participant_id),
                {
                    "$set": {
                        f"answers.{key}": value,
                        "updated_at": datetime.now(timezone.utc),
                    }
                },
                upsert=True,
            )
        except PyMongoError as exc:
            raise DraftStorageError("Could not save draft answer") from exc

    def clear(self, survey_id: str, participant_id: str) -> None:
        drafts = self._drafts()
        try:
            drafts.delete_one(self._filter(survey_id, participant_id))
        except PyMongoError as exc:
            raise DraftStorageError("Could not delete draft answers") from exc


def _connect():
    uri = os.environ.get("MONGODB_URI")
    database_name = os.environ.get("MONGODB_DATABASE")
    if not uri or not database_name:
        raise DraftStorageError("Set MONGODB_URI and MONGODB_DATABASE")
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        drafts = client[database_name][COLLECTION]
        drafts.create_index(
            [("survey_id", ASCENDING), ("participant_id", ASCENDING)],
            unique=True,
            name="survey_participant_unique",
        )
        drafts.create_index(
            "updated_at",
            expireAfterSeconds=DRAFT_EXPIRY_DAYS * 24 * 60 * 60,
            name="draft_expiry",
        )
    except (PyMongoError, ValueError) as exc:
        raise DraftStorageError("Could not configure draft storage") from exc
    return drafts
