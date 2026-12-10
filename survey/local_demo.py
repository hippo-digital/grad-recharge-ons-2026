"""Local demonstration of the complete invitation-link participant journey.

Turned on only when all of these are true:

- SURVEY_LOCAL_DEMO is exactly "1";
- the app runs in debug or testing mode (flask run --debug);
- the CODESPACES environment variable is not "true".

It then uses in-memory storage with three fictional participants and never
connects to MongoDB or sends email. Each fictional participant gets an
access code and sign-in link from Isaac's generator code when the server
starts (only the Argon2id hash is kept in the in-memory participants
collection). They are listed at /dev/invitations: that page stands in for
the recruitment company, which in the real study sends the links. The page and its controls answer only requests made directly
from this computer: requests from another address, or that came through a
proxy or port forwarder (they carry X-Forwarded-* or Forwarded headers),
get a 404. Everything is lost when the server stops.

This is not a development sign-in bypass: the participant still opens a
sign-in link and submits the normal sign-in form.
"""

import logging
import os
import secrets

from flask import (
    Blueprint,
    Flask,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    url_for,
)

from survey.csrf import csrf_token_is_valid
from survey.demo import DemoSurveyStateStore
from survey.auth.participants import new_participant, sign_in_link, utc_now
from survey.invitations import MemoryParticipants, ParticipantCollectionVerifier
from survey.mongo_drafts import MemoryDraftStore
from survey.questions import QUESTIONS
from survey.server_sessions import (
    MemorySessionStore,
    ServerSessionIdentity,
    fixed_store,
)
from survey.settings import check_base_url
from survey.survey_state import SurveyStateService

logger = logging.getLogger(__name__)

EXTENSION = "local_demo"
LOCAL_DEMO_SURVEY_ID = "local-demo-wellbeing"
LOCAL_BASE_URL = "http://127.0.0.1:5000"
LOOPBACK_ADDRESSES = frozenset({"127.0.0.1", "::1"})
PROXY_HEADERS = (
    "X-Forwarded-For",
    "X-Forwarded-Host",
    "X-Forwarded-Proto",
    "Forwarded",
)

# Fictional participant IDs in the generator's format. The application holds
# no names or email addresses: the recruitment company keeps those.
FICTIONAL_PARTICIPANTS = ("TEST-PART-AAAA", "TEST-PART-BBBB", "TEST-PART-CCCC")


def running_in_codespaces(environ=os.environ) -> bool:
    return environ.get("CODESPACES") == "true"


def is_direct_local_request() -> bool:
    """True only for a request from this computer that did not come
    through a proxy or port forwarder."""
    if request.remote_addr not in LOOPBACK_ADDRESSES:
        return False
    return not any(header in request.headers for header in PROXY_HEADERS)


def local_demo_requested(app: Flask) -> bool:
    if not app.config.get("SURVEY_LOCAL_DEMO"):
        return False
    if running_in_codespaces():
        logger.warning("SURVEY_LOCAL_DEMO is ignored in GitHub Codespaces")
        return False
    if not (app.debug or app.testing):
        logger.warning(
            "SURVEY_LOCAL_DEMO is ignored because the app is not in debug mode"
        )
        return False
    return True


class LocalDemoServices:
    def __init__(self, base_url: str = LOCAL_BASE_URL) -> None:
        accounts = [new_participant(pid) for pid in FICTIONAL_PARTICIPANTS]
        self.participants = MemoryParticipants(
            account.to_record("local-demo", utc_now()) for account in accounts
        )
        self.invitations = ParticipantCollectionVerifier.in_memory(self.participants)
        # Plaintext codes exist only in this process's memory, for the local page.
        self.links = {
            account.participant_id: sign_in_link(
                base_url, account.participant_id, account.access_code
            )
            for account in accounts
        }
        self.sessions = MemorySessionStore()
        self.identity = ServerSessionIdentity(fixed_store(self.sessions))
        self.drafts = MemoryDraftStore(question["key"] for question in QUESTIONS)
        self.survey_store = DemoSurveyStateStore()
        self.survey_service = SurveyStateService(self.survey_store)


def init_local_demo(app: Flask) -> LocalDemoServices | None:
    """Return in-memory services and register /dev, or None if not enabled."""
    if not local_demo_requested(app):
        return None
    # Links point at this computer only; SURVEY_BASE_URL may change the port.
    services = LocalDemoServices(
        check_base_url(
            os.environ.get("SURVEY_BASE_URL") or LOCAL_BASE_URL, allow_local_http=True
        )
    )
    if not app.config.get("SECRET_KEY"):
        # Sessions last only as long as the process, like the demo data.
        app.config["SECRET_KEY"] = secrets.token_hex(32)
    app.config.setdefault("SURVEY_ID", None)
    if not app.config["SURVEY_ID"]:
        app.config["SURVEY_ID"] = LOCAL_DEMO_SURVEY_ID
    app.extensions[EXTENSION] = services
    app.register_blueprint(bp)
    app.context_processor(banner)
    return services


bp = Blueprint("local_demo", __name__, url_prefix="/dev")


@bp.before_request
def only_direct_local_requests():
    if not (current_app.debug or current_app.testing):
        abort(404)
    if running_in_codespaces() or not is_direct_local_request():
        abort(404)
    if request.method == "POST" and not csrf_token_is_valid():
        abort(400)


@bp.after_request
def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def banner():
    """Shown on every page while the local demonstration is on."""
    return {
        "survey_demo_banner": {
            "variants": "red",
            "title": "Local demonstration",
            "description": (
                "Fictional participants and in-memory data, lost when the "
                "server stops. Sign-in links for the fictional participants "
                "are listed on a local page."
            ),
            "link": {
                "url": url_for("local_demo.invitations"),
                "text": "Open the invitation links",
            },
        }
    }


def _services() -> LocalDemoServices:
    return current_app.extensions[EXTENSION]


@bp.get("/invitations")
def invitations():
    services = _services()
    return render_template(
        "local_demo/invitations.html",
        links=services.links,
        survey_open=services.survey_store.is_open(current_app.config["SURVEY_ID"]),
    )


@bp.post("/survey-state")
def set_survey_state():
    state = request.form.get("state")
    if state not in ("open", "closed"):
        abort(400)
    _services().survey_store.set_open(current_app.config["SURVEY_ID"], state == "open")
    return redirect(url_for(".invitations"), code=303)
