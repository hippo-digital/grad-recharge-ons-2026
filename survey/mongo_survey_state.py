"""MongoDB persistence for survey availability and final submissions."""

import os
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Literal

from pymongo import ASCENDING, MongoClient, ReadPreference
from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import PyMongoError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from survey.survey_state import SurveyOutcome, SurveyStorageError


class MongoSurveyStateStore:
    def __init__(self, database: Database) -> None:
        self._database = database.with_options(
            read_preference=ReadPreference.PRIMARY,
            write_concern=WriteConcern("majority"),
        )
        self._surveys = self._database["survey_states"]
        self._submissions = self._database["survey_submissions"]
        try:
            self._submissions.create_index(
                [("survey_id", ASCENDING), ("participant_id", ASCENDING)],
                unique=True,
                name="survey_participant_unique",
            )
        except PyMongoError as exc:
            raise SurveyStorageError("Could not ensure submission uniqueness") from exc

    def close(self) -> None:
        self._database.client.close()

    def is_open(self, survey_id: str) -> bool:
        try:
            state = self._surveys.find_one({"_id": survey_id})
        except PyMongoError as exc:
            raise SurveyStorageError("Could not read survey availability") from exc
        if state is None or not isinstance(state.get("is_open"), bool):
            raise SurveyStorageError("Survey availability is missing or invalid")
        return state["is_open"]

    def is_completed(self, survey_id: str, participant_id: str) -> bool:
        try:
            return (
                self._submissions.find_one(
                    {"survey_id": survey_id, "participant_id": participant_id},
                    projection={"_id": 1},
                )
                is not None
            )
        except PyMongoError as exc:
            raise SurveyStorageError("Could not read participant completion") from exc

    def set_open(self, survey_id: str, is_open: bool) -> None:
        """Create or update availability on the same document submissions guard."""
        try:
            self._surveys.update_one(
                {"_id": survey_id},
                {
                    "$set": {"is_open": is_open},
                    "$setOnInsert": {"write_version": 0},
                },
                upsert=True,
            )
        except PyMongoError as exc:
            raise SurveyStorageError("Could not change survey availability") from exc

    def submit_final_answers(
        self, survey_id: str, participant_id: str, answers: Mapping[str, object]
    ) -> Literal[
        SurveyOutcome.SUBMITTED, SurveyOutcome.COMPLETED, SurveyOutcome.CLOSED
    ]:
        final_answers = dict(answers)

        def submit(
            session: ClientSession,
        ) -> Literal[
            SurveyOutcome.SUBMITTED, SurveyOutcome.COMPLETED, SurveyOutcome.CLOSED
        ]:
            # A write, not just a read, conflicts with concurrent closure.
            guard = self._surveys.update_one(
                {"_id": survey_id}, {"$inc": {"write_version": 1}}, session=session
            )
            if guard.matched_count != 1:
                raise SurveyStorageError("Survey availability is missing")

            existing = self._submissions.find_one(
                {"survey_id": survey_id, "participant_id": participant_id},
                projection={"_id": 1},
                session=session,
            )
            if existing is not None:
                return SurveyOutcome.COMPLETED

            state = self._surveys.find_one({"_id": survey_id}, session=session)
            if state is None or not isinstance(state.get("is_open"), bool):
                raise SurveyStorageError("Survey availability is missing or invalid")
            if not state["is_open"]:
                return SurveyOutcome.CLOSED

            self._submissions.insert_one(
                {
                    "survey_id": survey_id,
                    "participant_id": participant_id,
                    "answers": final_answers,
                    "submitted_at": datetime.now(timezone.utc),
                },
                session=session,
            )
            return SurveyOutcome.SUBMITTED

        try:
            with self._database.client.start_session() as session:
                return session.with_transaction(
                    submit,
                    read_concern=ReadConcern("snapshot"),
                    write_concern=WriteConcern("majority"),
                    read_preference=ReadPreference.PRIMARY,
                )
        except PyMongoError as exc:
            raise SurveyStorageError(
                "Could not determine whether the submission committed"
            ) from exc


def create_mongo_store_from_env() -> MongoSurveyStateStore:
    """Use the team's shared MONGODB_URI with an explicit database name."""
    uri = os.environ.get("MONGODB_URI")
    database_name = os.environ.get("MONGODB_DATABASE")
    if not uri or not database_name:
        raise SurveyStorageError("Set MONGODB_URI and MONGODB_DATABASE")
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    except (PyMongoError, ValueError) as exc:
        raise SurveyStorageError("Could not configure MongoDB") from exc
    try:
        return MongoSurveyStateStore(client[database_name])
    except SurveyStorageError:
        client.close()
        raise
    except (PyMongoError, ValueError) as exc:
        client.close()
        raise SurveyStorageError("Could not configure MongoDB") from exc
