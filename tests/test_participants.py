
import csv
import re
import stat

import pytest

from survey import generate_participants as cli
from survey.auth.participants import (
    ALPHABET,
    generate_participant_id,
    generate_participants,
)

ID_RE = re.compile(
    rf"^[{ALPHABET}]{{4}}-[{ALPHABET}]{{4}}-[{ALPHABET}]{{4}}$"
)


class FakeCollection:
    """Stands in for a pymongo collection."""

    def __init__(self, existing_ids=(), fail_insert=False):
        self.docs = [{"participant_id": i} for i in existing_ids]
        self.fail_insert = fail_insert
        self.indexes = []

    def create_index(self, key, unique=False):
        self.indexes.append((key, unique))

    def distinct(self, key):
        return [d[key] for d in self.docs]

    def insert_many(self, docs):
        if self.fail_insert:
            raise RuntimeError("database unavailable")
        self.docs.extend(docs)


# Participant ID generation


def test_participant_id_format():
    for _ in range(50):
        assert ID_RE.match(generate_participant_id())


def test_generate_participants_unique():
    participants = generate_participants(5)

    assert len(participants) == 5
    assert len({p.participant_id for p in participants}) == 5

    for participant in participants:
        assert ID_RE.match(participant.participant_id)


def test_generate_participants_skips_existing_ids(monkeypatch):
    ids = iter(["AAAA-AAAA-AAAA", "BBBB-BBBB-BBBB"])

    monkeypatch.setattr(
        "survey.auth.participants.generate_participant_id",
        lambda: next(ids),
    )

    [participant] = generate_participants(
        1,
        existing_ids={"AAAA-AAAA-AAAA"},
    )

    assert participant.participant_id == "BBBB-BBBB-BBBB"


def test_generate_participants_rejects_zero():
    with pytest.raises(ValueError):
        generate_participants(0)


def test_participant_record_contains_no_password():
    [participant] = generate_participants(1)

    record = participant.to_record("wave-1", cli.utc_now())

    assert set(record) == {
        "participant_id",
        "batch",
        "created_at",
        "survey_completed",
    }

    assert "password" not in record
    assert "password_hash" not in record


# Command-line tool


def args(tmp_path, *extra):
    return [
        "--count",
        "3",
        "--batch",
        "wave-1",
        "--output",
        str(tmp_path / "out.csv"),
        *extra,
    ]


def test_cli_writes_db_records_and_csv(tmp_path):
    collection = FakeCollection()

    assert cli.main(args(tmp_path), collection=collection) == 0

    assert ("participant_id", True) in collection.indexes
    assert len(collection.docs) == 3

    output = tmp_path / "out.csv"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600

    with output.open(newline="") as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 3
    assert set(rows[0]) == {"participant_id", "batch"}

    records = {
        document["participant_id"]: document
        for document in collection.docs
    }

    for row in rows:
        record = records[row["participant_id"]]

        assert row["batch"] == record["batch"] == "wave-1"
        assert "password" not in record
        assert "password_hash" not in record


def test_cli_default_output_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    cli.main(
        ["--count", "1", "--batch", "b1"],
        collection=FakeCollection(),
    )

    [output] = (
        tmp_path / "output"
    ).glob("participants-b1-*.csv")

    assert stat.S_IMODE(output.stat().st_mode) == 0o600


def test_cli_removes_csv_if_database_insert_fails(tmp_path):
    with pytest.raises(RuntimeError):
        cli.main(
            args(tmp_path),
            collection=FakeCollection(fail_insert=True),
        )

    assert not (tmp_path / "out.csv").exists()


@pytest.mark.parametrize(
    "bad",
    [
        ["--count", "0"],
        ["--batch", "../etc"],
    ],
)
def test_cli_rejects_bad_arguments(tmp_path, bad):
    with pytest.raises(SystemExit):
        cli.parse_args(args(tmp_path) + bad)


def test_cli_requires_batch():
    with pytest.raises(SystemExit):
        cli.parse_args([])
