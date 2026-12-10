import pytest
from pymongo.errors import OperationFailure

from survey.drafts import DraftStorageError
from survey.mongo_drafts import MongoDraftStore


class FakeDraftCollection:
    """Enough of a pymongo collection for MongoDraftStore."""

    def __init__(self, fail=False):
        self.documents = {}
        self.fail = fail

    def _check(self):
        if self.fail:
            raise OperationFailure("simulated failure")

    @staticmethod
    def _key(query):
        return (query["survey_id"], query["participant_id"])

    def find_one(self, query, projection=None):
        self._check()
        return self.documents.get(self._key(query))

    def update_one(self, query, update, upsert=False):
        self._check()
        document = self.documents.setdefault(self._key(query), {"answers": {}})
        for field, value in update["$set"].items():
            if field.startswith("answers."):
                document["answers"][field.removeprefix("answers.")] = value
            else:
                document[field] = value

    def delete_one(self, query):
        self._check()
        self.documents.pop(self._key(query), None)


def test_save_read_and_clear_answers():
    store = MongoDraftStore(FakeDraftCollection())

    assert store.get_answers("s", "p") == {}
    store.save_answer("s", "p", "happiness", 7)
    store.save_answer("s", "p", "anxiety", 2)
    store.save_answer("s", "p", "happiness", 8)

    assert store.get_answers("s", "p") == {"happiness": 8, "anxiety": 2}

    store.clear("s", "p")
    assert store.get_answers("s", "p") == {}


def test_answers_are_kept_per_survey_and_participant():
    store = MongoDraftStore(FakeDraftCollection())

    store.save_answer("s", "p1", "happiness", 1)
    store.save_answer("s", "p2", "happiness", 2)
    store.save_answer("t", "p1", "happiness", 3)

    assert store.get_answers("s", "p1") == {"happiness": 1}
    assert store.get_answers("s", "p2") == {"happiness": 2}
    assert store.get_answers("t", "p1") == {"happiness": 3}


def test_save_records_when_the_draft_changed():
    collection = FakeDraftCollection()

    MongoDraftStore(collection).save_answer("s", "p", "happiness", 7)

    assert collection.documents[("s", "p")]["updated_at"] is not None


@pytest.mark.parametrize("key", ["$where", "answers.x", "a.b", "", "Happiness"])
def test_unsafe_question_keys_are_refused(key):
    with pytest.raises(ValueError):
        MongoDraftStore(FakeDraftCollection()).save_answer("s", "p", key, 1)


@pytest.mark.parametrize(
    "operation",
    [
        lambda store: store.get_answers("s", "p"),
        lambda store: store.save_answer("s", "p", "happiness", 1),
        lambda store: store.clear("s", "p"),
    ],
)
def test_storage_errors_become_draft_storage_errors(operation):
    with pytest.raises(DraftStorageError):
        operation(MongoDraftStore(FakeDraftCollection(fail=True)))


def test_missing_configuration_is_a_draft_storage_error(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("MONGODB_DATABASE", raising=False)

    with pytest.raises(DraftStorageError):
        MongoDraftStore().get_answers("s", "p")
