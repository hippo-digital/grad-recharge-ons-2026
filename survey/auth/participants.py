
"""Generate pre-seeded participant accounts.

Each account receives a unique participant ID.
Authentication is handled separately through passwordless magic links.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

# Uppercase letters and digits without characters that are easy to confuse.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

ID_LENGTH = 12
ID_GROUP = 4


def _random_code(length: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def generate_participant_id() -> str:
    """Return a random ID such as 'K7QM-4XRP-9TBD'."""
    code = _random_code(ID_LENGTH)
    return "-".join(
        code[i : i + ID_GROUP]
        for i in range(0, ID_LENGTH, ID_GROUP)
    )


@dataclass(frozen=True)
class Participant:
    participant_id: str

    def to_record(self, batch: str, created_at: datetime) -> dict:
        """Return the participant database document."""
        return {
            "participant_id": self.participant_id,
            "batch": batch,
            "created_at": created_at,
            "survey_completed": False,
        }


def generate_participants(
    count: int,
    existing_ids=frozenset(),
    on_progress=None,
):
    """Generate participants with unique IDs."""
    if count < 1:
        raise ValueError("count must be at least 1")

    taken = set(existing_ids)
    participants = []

    while len(participants) < count:
        participant_id = generate_participant_id()

        if participant_id in taken:
            continue

        taken.add(participant_id)
        participants.append(Participant(participant_id))

        if on_progress:
            on_progress(len(participants), count)

    return participants


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
