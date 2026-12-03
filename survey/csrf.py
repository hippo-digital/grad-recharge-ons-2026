"""Form tokens that protect questionnaire forms against cross-site requests.

Provisional, with no extra dependency. If the team adopts Flask-WTF, its
CSRFProtect can replace this module; the templates already send the token in
a "csrf_token" field.

The token is the only value this module keeps in the Flask session cookie.
"""

import hmac
import secrets

from flask import request, session

SESSION_KEY = "_csrf_token"
FORM_FIELD = "csrf_token"


def csrf_token() -> str:
    """Return this browser session's form token, creating it if needed."""
    token = session.get(SESSION_KEY)
    if not isinstance(token, str) or not token:
        token = secrets.token_urlsafe(32)
        session[SESSION_KEY] = token
    return token


def csrf_token_is_valid() -> bool:
    """Return whether the submitted form carries this session's token."""
    expected = session.get(SESSION_KEY)
    submitted = request.form.get(FORM_FIELD, "")
    if not isinstance(expected, str) or not expected or not submitted:
        return False
    return hmac.compare_digest(submitted.encode(), expected.encode())
