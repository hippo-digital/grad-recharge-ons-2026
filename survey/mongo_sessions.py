"""MongoDB storage for server-side participant sessions.

Collection "participant_sessions", one document per session:

    _id               SHA-256 hash of the browser's session reference
    participant_id    the verified pseudonymous participant ID
    created_at        when the participant signed in
    expires_at        absolute expiry; a TTL index deletes the document after it
    idle_expires_at   idle expiry; moved forward on each request

The TTL monitor runs about once a minute, so every query also checks both
expiry times itself.
"""

from datetime import datetime

from pymongo import ReadPreference, ReturnDocument
from pymongo.database import Database
from pymongo.errors import PyMongoError
from pymongo.write_concern import WriteConcern

from survey.server_sessions import SessionStorageError

COLLECTION = "participant_sessions"


class MongoSessionStore:
    def __init__(self, database: Database) -> None:
        self._sessions = database.with_options(
            read_preference=ReadPreference.PRIMARY,
            write_concern=WriteConcern("majority"),
        )[COLLECTION]
        try:
            self._sessions.create_index(
                "expires_at", expireAfterSeconds=0, name="session_absolute_expiry"
            )
        except PyMongoError as exc:
            raise SessionStorageError("Could not prepare session storage") from exc

    def create(
        self,
        reference_hash: str,
        participant_id: str,
        created_at: datetime,
        expires_at: datetime,
        idle_expires_at: datetime,
    ) -> None:
        try:
            self._sessions.insert_one(
                {
                    "_id": reference_hash,
                    "participant_id": participant_id,
                    "created_at": created_at,
                    "expires_at": expires_at,
                    "idle_expires_at": idle_expires_at,
                }
            )
        except PyMongoError as exc:
            raise SessionStorageError("Could not store the session") from exc

    def find_active(
        self, reference_hash: str, now: datetime, idle_expires_at: datetime
    ) -> str | None:
        try:
            record = self._sessions.find_one_and_update(
                {
                    "_id": reference_hash,
                    "expires_at": {"$gt": now},
                    "idle_expires_at": {"$gt": now},
                },
                {"$set": {"idle_expires_at": idle_expires_at}},
                projection={"participant_id": 1},
                return_document=ReturnDocument.AFTER,
            )
        except PyMongoError as exc:
            raise SessionStorageError("Could not read the session") from exc
        if record is None:
            return None
        participant_id = record.get("participant_id")
        return participant_id if isinstance(participant_id, str) else None

    def delete(self, reference_hash: str) -> None:
        try:
            self._sessions.delete_one({"_id": reference_hash})
        except PyMongoError as exc:
            raise SessionStorageError("Could not delete the session") from exc
