"""Generate pre-seeded participant accounts.

Each account has a random participant ID and a random password. The
database record holds only the Argon2id hash of the password. The plaintext
password is returned once, so it can be written to the distribution CSV.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlencode

from survey.auth.passwords import hash_password

# Uppercase letters and digits without characters that are easy to confuse
# when read or typed: 0/O, 1/I/L.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # pragma: allowlist secret

ID_LENGTH = 12
ID_GROUP = 4
PASSWORD_LENGTH = 16  # about 79 bits of entropy with a 31-character alphabet


def _random_code(length: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def generate_participant_id() -> str:
    """Return a random ID such as 'K7QM-4XRP-9TBD'."""
    code = _random_code(ID_LENGTH)
    return "-".join(code[i : i + ID_GROUP] for i in range(0, ID_LENGTH, ID_GROUP))


def generate_password() -> str:
    """Return a random password for a participant."""
    return _random_code(PASSWORD_LENGTH)


def sign_in_link(base_url: str, participant_id: str) -> str:
    """Return the sign-in page URL with the participant ID filled in.

    The link holds only the ID, which is not secret. The participant still
    needs the password to sign in.
    """
    query = urlencode({"participant_id": participant_id})
    return f"{base_url.rstrip('/')}/sign-in?{query}"


@dataclass(frozen=True)
class Participant:
    participant_id: str
    password: str
    password_hash: str

    def to_record(self, batch: str, created_at: datetime) -> dict:
        """The database document. It never contains the plaintext password."""
        return {
            "participant_id": self.participant_id,
            "password_hash": self.password_hash,
            "batch": batch,
            "created_at": created_at,
            "survey_completed": False,
        }


def generate_participants(count: int, existing_ids=frozenset(), on_progress=None):
    """Return a list of `count` new participants with unique IDs.

    `existing_ids` are IDs already in the database, so a new batch never
    reuses one. `on_progress(done, count)` is called after each participant.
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
        password = generate_password()
        participants.append(
            Participant(participant_id, password, hash_password(password))
        )
        if on_progress:
            on_progress(len(participants), count)
    return participants


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
