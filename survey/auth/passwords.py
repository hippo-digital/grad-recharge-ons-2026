"""Password hashing for participant accounts.

Passwords are hashed with Argon2id, the algorithm OWASP recommends for
storing passwords. The hash string holds the salt and the cost parameters,
so it is the only value that needs to be stored.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Return an Argon2id hash of the password, safe to store in the database."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Return True if the password matches the stored hash."""
    try:
        return _hasher.verify(password_hash, password)
    except VerificationError, InvalidHashError:
        return False
