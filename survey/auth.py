"""Participant sign-in with an access code.

A participant signs in with the 12-character code from their invitation. They
can type it into the sign-in form, or select the link in the invitation email.
Neither needs a username or a password.

The link looks like /start#K7QF-9XM2-PT4H. The code is after the "#", so the
browser never sends it to the server, and it can't end up in a web server log,
a load balancer log or a proxy log. A small script (static/start.js) reads the
code and sends it to /sign-in in a POST request, which has no code in its URL.

The database stores only a hash of each code (see models.hash_code). The code
is hashed here, before the database lookup, so even a log of the SQL queries
holds only the hash.

routes.py calls these functions. It holds no sign-in logic of its own.
"""

from dataclasses import dataclass

from flask import current_app, session

from survey.models import Participant

# The length that models.generate_code() makes, without the hyphens.
CODE_LENGTH = 12

ERROR_MISSING = "Enter an access code"
ERROR_LENGTH = f"Enter a {CODE_LENGTH}-character access code"
# The same message for a wrong, used-up or revoked code, so the page doesn't
# tell anyone which codes exist.
ERROR_NOT_RECOGNISED = (
    "Access code not recognised. Check you have entered it correctly."
)


@dataclass
class SignInResult:
    participant: Participant | None = None
    error: str | None = None


def clean_code(raw: str | None) -> str:
    """Remove spaces and hyphens and make the code upper case, so that
    "abcd efgh jkmn" and "ABCD-EFGH-JKMN" are the same code."""
    if raw is None:
        return ""
    return "".join(raw.split()).replace("-", "").upper()


def check_access_code(raw: str | None) -> SignInResult:
    """Check a code that a participant typed or followed a link with.

    Returns the participant if the code is recognised, or an error message.
    The code is never logged, only the reason that it failed.
    """
    code = clean_code(raw)
    if not code:
        return failed(ERROR_MISSING, "no code")
    if len(code) != CODE_LENGTH:
        return failed(ERROR_LENGTH, "wrong length")

    participant = Participant.find_by_code(code)
    if participant is None or participant.status == "revoked":
        return failed(ERROR_NOT_RECOGNISED, "not recognised or revoked")
    return SignInResult(participant=participant)


def failed(error: str, reason: str) -> SignInResult:
    current_app.logger.info("Sign-in failed: %s", reason)
    return SignInResult(error=error)


def sign_in(participant: Participant) -> None:
    """Remember the participant in the session cookie.

    The old session is cleared first, so a session that existed before sign-in
    can't be reused (this prevents session fixation).
    """
    session.clear()
    session["participant_id"] = participant.id


def sign_out() -> None:
    session.clear()


def is_signed_in() -> bool:
    return "participant_id" in session


def protect_page(response):
    """Headers for the pages that take an access code.

    The page isn't cached, and the browser doesn't tell other websites which
    page the participant came from.
    """
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
