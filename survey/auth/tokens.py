
import secrets
import hashlib


def generate_token():
    # Generate a cryptographically secure authentication token.
    return secrets.token_urlsafe(32)


def hash_token(token):
    # Hash the token before storing it in the database.
    return hashlib.sha256(token.encode()).hexdigest()
