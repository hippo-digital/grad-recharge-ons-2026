"""Sign in with a participant ID and access code.

GET /sign-in
    Isaac's form (feature/access-code-sign-in, 6e200cf). The sign-in link
    the recruitment company sends, /sign-in?participant_id=...&access_code=...,
    fills it in. Opening the link never signs anyone in: the participant
    still selects the button, so email scanners and link previews cannot
    start sessions, and another site cannot sign a browser in.
POST /sign-in
    Checks the form token, then the ID and code with Isaac's authenticate()
    (survey/invitations.py), then starts a new server-side session
    (survey/server_sessions.py), capped at the invitation's expiry if the
    record has one. Redirects to the welcome page, so the code leaves the
    address bar. The code is reusable: the same link works again later or on
    another device.

Integration changes from Isaac's route (see docs/invitation-integration.md):

- A server-side session, not participant_id in the signed cookie.
- A form token (survey/csrf.py) on the form.
- The survey_completed flag is not checked here. The transactional
  submission record is authoritative, and every questionnaire page checks
  it, so a participant who has submitted sees *Already completed*.
- MongoDB comes from MONGODB_URI and MONGODB_DATABASE (survey/composition.py),
  never the fixed database name in survey/database.py.
- Storage failures fail closed and are logged by exception type only.
"""

import logging

from flask import (
    Blueprint,
    abort,
    current_app,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

from survey.csrf import csrf_token_is_valid
from survey.invitations import InvitationStorageError
from survey.journey import JourneyUnavailable, current_identity
from survey.routes import note_signed_in_participant
from survey.server_sessions import SessionStorageError
from survey.survey_integration import service_unavailable_response
from survey.survey_state import error_types

logger = logging.getLogger(__name__)

bp = Blueprint("invitation", __name__)

EXTENSION = "invitation_verifier"
MISSING_ERROR = "Enter your participant ID and access code."
WRONG_ERROR = "The participant ID or access code is not correct."


@bp.before_request
def show_sign_out_to_signed_in_participants():
    # The survey blueprint's check runs only for its own pages. Display only.
    note_signed_in_participant()


@bp.after_request
def never_cache(response):
    # The page can hold the access code (from the link) and the form token.
    response.headers["Cache-Control"] = "no-store"
    return response


def _verifier():
    """Return the configured CredentialVerifier, or None if unavailable."""
    provider = current_app.extensions.get(EXTENSION)
    if provider is None:
        logger.error("Sign-in is unavailable: no participant verifier is configured")
        return None
    try:
        return provider()
    except Exception as exc:
        # Driver errors may quote connection details: log the types only.
        logger.error("Sign-in is unavailable (%s)", error_types(exc))
        return None


def _session_starter():
    """Return the identity's start_session, or None if sessions are unusable."""
    try:
        identity = current_identity()
    except JourneyUnavailable as exc:
        logger.error("Sign-in unavailable: %s", exc)
        return None
    start_session = getattr(identity, "start_session", None)
    if start_session is None:
        logger.error("Sign-in unavailable: identity cannot start sessions")
    return start_session


def _render(participant_id="", access_code="", error=None, status=200):
    return make_response(
        render_template(
            "invitation/sign_in.html",
            participant_id=participant_id,
            access_code=access_code,
            error=error,
        ),
        status,
    )


@bp.get("/sign-in")
def sign_in():
    # A form token needs a session, and a session needs SECRET_KEY.
    if _session_starter() is None:
        return service_unavailable_response()
    return _render(
        request.args.get("participant_id", "")[:64],
        request.args.get("access_code", "")[:64],
    )


@bp.post("/sign-in")
def submit_sign_in():
    if not csrf_token_is_valid():
        abort(400)
    participant_id = request.form.get("participant_id", "").strip()[:64]
    access_code = request.form.get("access_code", "").strip()
    if not participant_id or not access_code:
        return _render(participant_id, access_code, MISSING_ERROR, 400)

    start_session = _session_starter()
    verifier = _verifier() if start_session is not None else None
    if verifier is None:
        return service_unavailable_response()

    try:
        grant = verifier.verify(participant_id, access_code)
    except InvitationStorageError as exc:
        logger.error("Could not check a sign-in (%s)", error_types(exc))
        return service_unavailable_response()
    if grant is None:
        # Never echo the access code back.
        return _render(participant_id, error=WRONG_ERROR, status=400)

    try:
        start_session(grant.participant_id, not_after=grant.expires_at)
    except SessionStorageError as exc:
        logger.error("Could not start a session (%s)", error_types(exc))
        return service_unavailable_response()
    except ValueError:
        # The invitation expired between the check and the session start.
        return _render(participant_id, error=WRONG_ERROR, status=400)
    return redirect(url_for("survey.index"), code=303)
