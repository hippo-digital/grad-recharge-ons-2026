import csv
import re
import stat

import pytest
from fakes import FakeCollection

from survey import generate_participants as cli
from survey.auth.participants import (
    ALPHABET,
    authenticate,
    format_participant_id,
    generate_access_code,
    generate_participant_id,
    generate_participants,
    normalise_code,
    sign_in_link,
)
from survey.auth.passwords import verify_password

CHAR = f"[{ALPHABET}]"
ID_RE = re.compile(rf"^{CHAR}{{4}}-{CHAR}{{4}}-{CHAR}{{4}}$")
CODE_RE = re.compile(rf"^{CHAR}{{4}}-{CHAR}{{4}}-{CHAR}{{4}}-{CHAR}{{4}}$")


# Generating IDs and access codes


def test_participant_id_format():
    for _ in range(50):
        assert ID_RE.match(generate_participant_id())


def test_access_code_format():
    for _ in range(50):
        assert CODE_RE.match(generate_access_code())


def test_generate_participants_unique_with_hashed_codes():
    participants = generate_participants(5)

    assert len({p.participant_id for p in participants}) == 5
    assert len({p.access_code for p in participants}) == 5
    for p in participants:
        assert p.access_code_hash.startswith("$argon2id$")
        assert verify_password(p.access_code_hash, normalise_code(p.access_code))


def test_generate_participants_skips_existing_ids(monkeypatch):
    ids = iter(["AAAA-AAAA-AAAA", "BBBB-BBBB-BBBB"])
    monkeypatch.setattr(
        "survey.auth.participants.generate_participant_id", lambda: next(ids)
    )

    [participant] = generate_participants(1, existing_ids={"AAAA-AAAA-AAAA"})

    assert participant.participant_id == "BBBB-BBBB-BBBB"


def test_generate_participants_rejects_zero():
    with pytest.raises(ValueError):
        generate_participants(0)


def test_record_has_hash_but_no_access_code_or_email():
    [participant] = generate_participants(1)
    record = participant.to_record("wave-1", cli.utc_now())

    assert set(record) == {
        "participant_id",
        "access_code_hash",
        "batch",
        "created_at",
        "survey_completed",
    }
    assert participant.access_code not in str(record)
    assert normalise_code(participant.access_code) not in str(record)


# Signing in


@pytest.fixture
def signed_up():
    [participant] = generate_participants(1)
    collection = FakeCollection()
    collection.insert_many([participant.to_record("wave-1", cli.utc_now())])
    return collection, participant


def test_authenticate_with_correct_code(signed_up):
    collection, p = signed_up
    assert authenticate(collection, p.participant_id, p.access_code)


def test_authenticate_accepts_typing_variations(signed_up):
    collection, p = signed_up
    sloppy_id = p.participant_id.replace("-", " ").lower()
    sloppy_code = p.access_code.replace("-", "").lower()
    assert authenticate(collection, sloppy_id, sloppy_code)


def test_authenticate_rejects_wrong_code(signed_up):
    collection, p = signed_up
    assert authenticate(collection, p.participant_id, "AAAA-AAAA-AAAA-AAAA") is None


def test_authenticate_rejects_unknown_id(signed_up):
    collection, p = signed_up
    assert authenticate(collection, "ZZZZ-ZZZZ-ZZZZ", p.access_code) is None


def test_format_participant_id():
    assert format_participant_id(" k7qm 4xrp-9tbd ") == "K7QM-4XRP-9TBD"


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

    output = tmp_path / "out.csv"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    with output.open(newline="") as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 3
    assert list(rows[0]) == ["participant_id", "access_code", "sign_in_link", "batch"]
    for row in rows:
        assert CODE_RE.match(row["access_code"])
        assert row["sign_in_link"] == sign_in_link(
            "https://survey.example", row["participant_id"], row["access_code"]
        )
        record = collection.find_one({"participant_id": row["participant_id"]})
        assert record["batch"] == "wave-1"
        assert row["access_code"] not in str(record)
        # The code in the CSV signs in to the account in the database.
        assert authenticate(collection, row["participant_id"], row["access_code"])


def test_cli_default_output_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    cli.main(
        ["--count", "1", "--batch", "b1", "--base-url", "http://localhost:5000"],
        collection=FakeCollection(),
    )

    [output] = (tmp_path / "output").glob("participants-b1-*.csv")
    assert stat.S_IMODE(output.stat().st_mode) == 0o600


def test_cli_removes_csv_if_database_insert_fails(tmp_path):
    with pytest.raises(RuntimeError):
        cli.main(args(tmp_path), collection=FakeCollection(fail_insert=True))

    assert not (tmp_path / "out.csv").exists()


@pytest.mark.parametrize(
    "bad",
    [["--count", "0"], ["--batch", "../etc"], ["--base-url", "localhost:5000"]],
)
def test_cli_rejects_bad_arguments(tmp_path, bad):
    with pytest.raises(SystemExit):
        cli.parse_args(args(tmp_path) + bad)


def test_cli_requires_batch():
    with pytest.raises(SystemExit):
        cli.parse_args(["--base-url", "http://localhost:5000"])


def test_cli_requires_base_url(monkeypatch):
    monkeypatch.delenv("BASE_URL", raising=False)
    with pytest.raises(SystemExit):
        cli.parse_args(["--batch", "wave-1"])


def test_cli_reads_base_url_from_environment(monkeypatch):
    monkeypatch.setenv("BASE_URL", "http://localhost:5000")
    assert cli.parse_args(["--batch", "wave-1"]).base_url == "http://localhost:5000"


def test_sign_in_link():
    link = sign_in_link(
        "http://localhost:5000/", "K7QM-4XRP-9TBD", "8YES-SZEJ-V7M9-4YSE"
    )
    assert link == (
        "http://localhost:5000/sign-in"
        "?participant_id=K7QM-4XRP-9TBD&access_code=8YES-SZEJ-V7M9-4YSE"
    )
