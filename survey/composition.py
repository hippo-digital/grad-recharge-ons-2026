"""Production services, created from the environment when first needed.

Nothing here connects at import or when the app is created. Each service is
built on first use and kept for the life of the worker. If building fails
(a setting is missing, MongoDB is unreachable), the request that needed it
fails closed (sign-in or the questionnaire shows "Service temporarily
unavailable") and the next request tries again.

Sessions, drafts and the participant lookup for sign-in (Isaac's
participants collection and authenticate(), survey/invitations.py) share one
MongoDB client, on MONGODB_DATABASE. The survey state service keeps its own lifecycle in
survey/journey.py, unchanged from the statutory checkpoint.
"""

import atexit
import os
import threading
from collections.abc import Callable, Mapping

from flask import Flask
from pymongo import MongoClient
from pymongo.database import Database

from survey.drafts import DraftStorageError
from survey.invitations import ParticipantCollectionVerifier
from survey.mongo_drafts import MongoDraftStore
from survey.mongo_sessions import MongoSessionStore
from survey.questions import QUESTIONS
from survey.server_sessions import ServerSessionIdentity
from survey.settings import ConfigurationError

QUESTION_KEYS = tuple(question["key"] for question in QUESTIONS)


class Lazy:
    """Call build() once it succeeds; until then, try again on each call."""

    def __init__(self, build: Callable[[], object]) -> None:
        self._build = build
        self._lock = threading.Lock()
        self.built_store = None

    def __call__(self):
        if self.built_store is None:
            with self._lock:
                if self.built_store is None:
                    self.built_store = self._build()
        return self.built_store


class MongoConnection:
    """One MongoClient per worker, from MONGODB_URI and MONGODB_DATABASE."""

    def __init__(self, environ: Mapping[str, str]) -> None:
        self._environ = environ
        self._get = Lazy(self._connect)

    def _connect(self) -> Database:
        uri = self._environ.get("MONGODB_URI")
        name = self._environ.get("MONGODB_DATABASE")
        if not uri or not name:
            raise ConfigurationError("Set MONGODB_URI and MONGODB_DATABASE")
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        atexit.register(client.close)
        return client[name]

    def database(self) -> Database:
        return self._get()


class LazyDraftStore:
    """A DraftStore that builds the MongoDB store on first use."""

    def __init__(self, build: Callable[[], object]) -> None:
        self._lazy = Lazy(build)

    def _store(self):
        try:
            return self._lazy()
        except DraftStorageError:
            raise
        except Exception as exc:
            raise DraftStorageError("Draft storage is unavailable") from exc

    def get_answers(self, survey_id, participant_id):
        return self._store().get_answers(survey_id, participant_id)

    def save_answer(self, survey_id, participant_id, key, value):
        return self._store().save_answer(survey_id, participant_id, key, value)

    def clear(self, survey_id, participant_id):
        return self._store().clear(survey_id, participant_id)


class ProductionServices:
    def __init__(self, app: Flask, environ: Mapping[str, str] | None = None) -> None:
        self._app = app
        self._environ = os.environ if environ is None else environ
        self.connection = MongoConnection(self._environ)
        self.identity = ServerSessionIdentity(
            Lazy(lambda: MongoSessionStore(self.connection.database()))
        )
        self.draft_store = LazyDraftStore(
            lambda: MongoDraftStore(self.connection.database(), QUESTION_KEYS)
        )
        self.invitation_verifier = ParticipantCollectionVerifier(
            lambda: self.connection.database()["participants"]
        )
