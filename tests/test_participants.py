import csv
import re
import stat

import pytest

from survey import generate_participants as cli
from survey.auth.participants import (
    ALPHABET,
    generate_participant_id,
    generate_participants,
    generate_password,
    sign_in_link,
)
from survey.auth.passwords import hash_password, verify_password

ID_RE = re.compile(rf"^[{ALPHABET}]{{4}}-[{ALPHABET}]{{4}}-[{ALPHABET}]{{4}}$")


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


# Passwords


def test_hash_is_argon2id_and_verifies():
    password_hash = hash_password("CORRECT-PASSWORD")
    assert password_hash.startswith("$argon2id$")
    assert "CORRECT-PASSWORD" not in password_hash
    assert verify_password(password_hash, "CORRECT-PASSWORD")


def test_wrong_password_and_bad_hash_do_not_verify():
    assert not verify_password(hash_password("right"), "wrong")
    assert not verify_password("not-a-hash", "anything")


def test_same_password_gets_different_salted_hashes():
    assert hash_password("same") != hash_password("same")


# Generation


def test_participant_id_format():
    for _ in range(50):
        assert ID_RE.match(generate_participant_id())


def test_password_format():
    password = generate_password()
    assert len(password) == 16
    assert set(password) <= set(ALPHABET)


def test_sign_in_link_contains_id_but_no_password():
    link = sign_in_link("https://survey.example/", "AAAA-BBBB-CCCC")
    assert link == "https://survey.example/sign-in?participant_id=AAAA-BBBB-CCCC"


def test_generate_participants_unique_and_hashed():
    participants = generate_participants(5)
    assert len({p.participant_id for p in participants}) == 5
    for p in participants:
        assert verify_password(p.password_hash, p.password)


def test_generate_participants_skips_existing_ids(monkeypatch):
    ids = iter(["AAAA-AAAA-AAAA", "BBBB-BBBB-BBBB"])
    monkeypatch.setattr(
        "survey.auth.participants.generate_participant_id", lambda: next(ids)
    )
    [p] = generate_participants(1, existing_ids={"AAAA-AAAA-AAAA"})
    assert p.participant_id == "BBBB-BBBB-BBBB"


def test_generate_participants_rejects_zero():
    with pytest.raises(ValueError):
        generate_participants(0)


def test_record_has_no_plaintext_password():
    [p] = generate_participants(1)
    record = p.to_record("wave-1", cli.utc_now())
    assert set(record) == {
        "participant_id",
        "password_hash",
        "batch",
        "created_at",
        "survey_completed",
    }
    assert p.password not in str(record)


# Command-line tool


def args(tmp_path, *extra):
    return [
        "--count",
        "3",
        "--batch",
        "wave-1",
        "--base-url",
        "https://survey.example",
        "--output",
        str(tmp_path / "out.csv"),
        *extra,
    ]


def test_cli_writes_db_records_and_csv(tmp_path):
    collection = FakeCollection()
    assert cli.main(args(tmp_path), collection=collection) == 0

    assert ("participant_id", True) in collection.indexes
    assert len(collection.docs) == 3

    out = tmp_path / "out.csv"
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    with out.open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 3

    records = {d["participant_id"]: d for d in collection.docs}
    for row in rows:
        record = records[row["participant_id"]]
        assert row["batch"] == record["batch"] == "wave-1"
        assert row["sign_in_link"].endswith(f"participant_id={row['participant_id']}")
        assert row["password"] not in str(record)
        assert verify_password(record["password_hash"], row["password"])


def test_cli_default_output_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli.main(
        ["--count", "1", "--batch", "b1", "--base-url", "https://x.example"],
        collection=FakeCollection(),
    )
    [out] = (tmp_path / "output").glob("participants-b1-*.csv")
    assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_cli_removes_csv_if_database_insert_fails(tmp_path):
    with pytest.raises(RuntimeError):
        cli.main(args(tmp_path), collection=FakeCollection(fail_insert=True))
    assert not (tmp_path / "out.csv").exists()


@pytest.mark.parametrize(
    "bad",
    [
        ["--count", "0"],
        ["--batch", "../etc"],
        ["--base-url", "survey.example"],
    ],
)
def test_cli_rejects_bad_arguments(tmp_path, bad):
    with pytest.raises(SystemExit):
        cli.parse_args(args(tmp_path) + bad)


def test_cli_requires_base_url(monkeypatch):
    monkeypatch.delenv("SURVEY_BASE_URL", raising=False)
    with pytest.raises(SystemExit):
        cli.parse_args(["--batch", "wave-1"])


def test_cli_reads_base_url_from_environment(monkeypatch):
    monkeypatch.setenv("SURVEY_BASE_URL", "https://env.example")
    assert cli.parse_args(["--batch", "wave-1"]).base_url == "https://env.example"
