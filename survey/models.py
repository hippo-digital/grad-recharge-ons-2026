import hashlib
import secrets
import uuid

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# Letters and numbers that are hard to mix up (no 0/O, 1/I/L).
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def generate_code() -> str:
    """Make a random access code like K7QF-9XM2-PT4H (about 59 bits of randomness)."""
    chars = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    return f"{chars[0:4]}-{chars[4:8]}-{chars[8:12]}"


def hash_code(code: str) -> str:
    """We never store the code itself, only this hash of it."""
    cleaned = code.strip().upper().replace("-", "").replace(" ", "")
    return hashlib.sha256(cleaned.encode()).hexdigest()


class Participant(db.Model):
    # A random ID. It is not linked to any name or email.
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    code_hash = db.Column(db.String(64), unique=True, nullable=False)

    # Answers, 0 to 10. Empty (None) until answered.
    q1 = db.Column(db.Integer)
    q2 = db.Column(db.Integer)
    q3 = db.Column(db.Integer)
    q4 = db.Column(db.Integer)

    # not_started, in_progress, completed or revoked
    status = db.Column(db.String(20), nullable=False, default="not_started")

    @classmethod
    def find_by_code(cls, code: str):
        return cls.query.filter_by(code_hash=hash_code(code)).first()


def create_participants(count: int) -> list[tuple[str, str]]:
    """Create participants and return (id, code) pairs. Codes are only available here."""
    created = []
    for _ in range(count):
        code = generate_code()
        participant = Participant(code_hash=hash_code(code))
        db.session.add(participant)
        db.session.flush()  # gives the participant its ID
        created.append((participant.id, code))
    db.session.commit()
    return created
