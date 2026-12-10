"""Pre-generated participant accounts.

Each account has a participant ID and a secret access code. The database
stores only an Argon2id hash of the access code. No email addresses or other
personal details are stored.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlencode

from survey.auth.passwords import hash_password, verify_password

# Uppercase letters and digits without characters that are easy to confuse:
# 0/O and 1/I/L.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
GROUP = 4

ID_LENGTH = 12  # for example K7QM-4XRP-9TBD
ACCESS_CODE_LENGTH = 16  # for example 8YES-SZEJ-V7M9-4YSE, about 79 bits


def _random_code(length: int) -> str:
    code = "".join(secrets.choice(ALPHABET) for _ in range(length))
    return "-".join(code[i : i + GROUP] for i in range(0, length, GROUP))


def generate_participant_id() -> str:
    """Return a random participant ID such as 'K7QM-4XRP-9TBD'."""
    return _random_code(ID_LENGTH)


def generate_access_code() -> str:
    """Return a random access code such as '8YES-SZEJ-V7M9-4YSE'."""
    return _random_code(ACCESS_CODE_LENGTH)


def normalise_code(code: str) -> str:
    """Make typed input match the stored form.

    Participants may type lower case, or leave out or add spaces and hyphens.
    """
    return "".join(ch for ch in code.upper() if ch.isalnum())


def format_participant_id(participant_id: str) -> str:
    """Turn typed input into the stored ID format, for example 'K7QM-4XRP-9TBD'."""
    code = normalise_code(participant_id)
    return "-".join(code[i : i + GROUP] for i in range(0, len(code), GROUP))


def sign_in_link(base_url: str, participant_id: str, access_code: str) -> str:
    """Return the link that opens the sign-in page with both fields filled in.

    The link contains the access code, so anyone who has it can sign in.
    """
    query = urlencode({"participant_id": participant_id, "access_code": access_code})
    return f"{base_url.rstrip('/')}/sign-in?{query}"


@dataclass(frozen=True)
class Participant:
    participant_id: str
    access_code: str  # plaintext: only ever written to the CSV
    access_code_hash: str

    def to_record(self, batch: str, created_at: datetime) -> dict:
        """The database document. It never contains the plaintext access code."""
        return {
            "participant_id": self.participant_id,
            "access_code_hash": self.access_code_hash,
            "batch": batch,
            "created_at": created_at,
            "survey_completed": False,
        }


def new_participant(participant_id: str) -> Participant:
    access_code = generate_access_code()
    return Participant(
        participant_id, access_code, hash_password(normalise_code(access_code))
    )


def generate_participants(count: int, existing_ids=frozenset(), on_progress=None):
    """Return `count` new participants with IDs not in `existing_ids`.

    `on_progress(done, count)` is called after each participant.
    """
    if count < 1:
        raise ValueError("count must be at least 1")

    taken = set(existing_ids)
    participants = []
    while len(participants) < count:
        participant_id = generate_participant_id()
        if participant_id in taken:
            continue
        taken.add(participant_id)
        participants.append(new_participant(participant_id))
        if on_progress:
            on_progress(len(participants), count)
    return participants


# A real hash to check against when the ID doesn't exist, so a wrong ID takes
# as long as a wrong access code and doesn't reveal which IDs exist.
_DUMMY_HASH = hash_password("not-a-real-access-code")


def authenticate(collection, participant_id: str, access_code: str):
    """Return the participant document if the ID and access code match, else None."""
    participant = collection.find_one(
        {"participant_id": format_participant_id(participant_id)}
    )
    stored_hash = participant["access_code_hash"] if participant else _DUMMY_HASH
    if verify_password(stored_hash, normalise_code(access_code)) and participant:
        return participant
    return None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
